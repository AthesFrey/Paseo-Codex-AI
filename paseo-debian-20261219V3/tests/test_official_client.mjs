import assert from 'node:assert/strict';
import {spawn, execFileSync, execFile} from 'node:child_process';
import {randomBytes} from 'node:crypto';
import {createServer as createPortProbe} from 'node:net';
import {promisify} from 'node:util';
import {createRequire} from 'node:module';
import {createServer} from 'node:https';
import {Agent} from 'node:https';
import {mkdtemp, mkdir, readFile, rm, symlink, writeFile} from 'node:fs/promises';
import path from 'node:path';
import os from 'node:os';
import {fileURLToPath, pathToFileURL} from 'node:url';
import {setTimeout as delay} from 'node:timers/promises';
import test from 'node:test';

const apps = process.env.PASEO_TEST_APPS;
test('current official client owner IPC, password and protected TLS transport', {skip: !apps, timeout: 45000}, async t => {
  const require = createRequire(path.join(path.resolve(apps), 'package.json'));
  const load = name => import(pathToFileURL(require.resolve(name)).href);
  const {createHostClient} = await load('@getpaseo/client/node');
  const {serializeRelayConnectionUri} = await load('@getpaseo/protocol/daemon-endpoints');
  const {parseConnectionOfferFromUrl} = await load('@getpaseo/protocol/connection-offer-wire');
  const {openDaemonSecureChannel, importPublicKey, importSecretKey} = await load('@getpaseo/relay/e2ee');
  const {WebSocket, WebSocketServer} = require('ws');
  const root = await mkdtemp(path.join(process.env.TMPDIR || os.tmpdir(), 'pv3-'));
  const home = path.join(root, 'home');
  const runtime = path.join(root, 'run');
  t.after(() => rm(root, {recursive: true, force: true}));
  await Promise.all([mkdir(home, {mode: 0o700}), mkdir(runtime, {mode: 0o700}), symlink(path.resolve(apps), path.join(root, 'apps'))]);
  execFileSync('openssl', ['req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-days', '1',
    '-subj', '/CN=127.0.0.1', '-addext', 'subjectAltName=IP:127.0.0.1',
    '-keyout', path.join(root, 'tls.key'), '-out', path.join(root, 'tls.crt')], {stdio: 'ignore'});
  const cert = await readFile(path.join(root, 'tls.crt'));
  const tlsServer = createServer({key: await readFile(path.join(root, 'tls.key')), cert});
  await new Promise(resolve => tlsServer.listen(0, '127.0.0.1', resolve));
  const portProbe = createPortProbe();
  await new Promise(resolve => portProbe.listen(0, '127.0.0.1', resolve));
  const listen = '127.0.0.1:' + portProbe.address().port;
  await new Promise(resolve => portProbe.close(resolve));
  const config = {
    version: 1,
    daemon: {
      listen, hostnames: ['127.0.0.1', 'localhost'],
      relay: {
        enabled: true, endpoint: '127.0.0.1:9', publicEndpoint: '127.0.0.1:' + tlsServer.address().port,
        useTls: true, publicUseTls: true, requireProtectedSecurity: true,
      },
    },
    features: {webUi: {enabled: false}, dictation: {enabled: false}, voiceMode: {enabled: false}},
    agents: {providers: Object.fromEntries(['codex', 'claude', 'opencode', 'pi'].map(id => [id, {enabled: false}]))},
  };
  await writeFile(path.join(home, 'config.json'), JSON.stringify(config), {mode: 0o600});
  const password = randomBytes(32).toString('hex');
  const passwordFile = path.join(home, 'daemon-password.env');
  await writeFile(passwordFile, 'PASEO_PASSWORD=' + password + '\n', {mode: 0o600});
  const cliPackage = require.resolve('@getpaseo/cli/package.json');
  const daemon = spawn(process.execPath, [path.join(path.dirname(cliPackage), 'bin/paseo'), 'daemon', 'run', '--home', home], {
    env: {
      HOME: root, CODEX_HOME: path.join(root, 'codex'), PASEO_HOME: home, PASEO_PASSWORD: password,
      PATH: process.env.PATH, TMPDIR: root, XDG_CACHE_HOME: root, XDG_RUNTIME_DIR: runtime,
    }, stdio: ['ignore', 'pipe', 'pipe'], cwd: root,
  });
  const clients = [];
  const sockets = new Set();
  let wss;
  let privateLog = '';
  daemon.stdout.on('data', data => { privateLog += data; });
  daemon.stderr.on('data', data => { privateLog += data; });
  t.after(async () => {
    for (const client of clients) await client.close().catch(() => {});
    for (const socket of sockets) socket.terminate();
    wss?.close();
    if (tlsServer) await new Promise(resolve => tlsServer.close(resolve));
    daemon.kill('SIGTERM');
    if (daemon.exitCode === null && daemon.signalCode === null) {
      await Promise.race([new Promise(resolve => daemon.once('exit', resolve)), delay(4000)]);
    }
    if (daemon.exitCode === null && daemon.signalCode === null) daemon.kill('SIGKILL');
  });
  let instance;
  for (let attempt = 0; attempt < 100; attempt++) {
    if (daemon.exitCode !== null) throw Error('isolated daemon failed to start, exit=' + daemon.exitCode);
    try {
      instance = JSON.parse(await readFile(path.join(home, 'paseo.pid'), 'utf8'));
      if (instance.ownerEndpoint && instance.listen && !instance.listen.endsWith(':0')) break;
    } catch {}
    await delay(100);
  }
  assert.ok(instance?.ownerEndpoint, 'current supervisor must publish ownerEndpoint');
  assert.equal(path.dirname(instance.ownerEndpoint), path.join(runtime, 'paseo'));
  assert.ok(!instance.listen.endsWith(':0'), 'current supervisor must publish the bound port');
  const options = {clientId: 'v3-integration', clientType: 'cli', connectTimeoutMs: 8000, reconnect: {enabled: false}, logger: {debug(){}, info(){}, warn(){}, error(){}}};
  const owner = createHostClient('unix://' + instance.ownerEndpoint, options);
  clients.push(owner);
  await owner.connect();
  const status = await owner.getDaemonStatus({includeProviders: false, timeout: 5000});
  assert.equal(status.serverId, instance.serverId);
  assert.equal(status.passwordConfigured, true);
  assert.equal(status.passwordManagedByEnv, true);
  const pairing = await owner.getDaemonPairingOffer({timeout: 5000});
  assert.equal(pairing.relayEnabled, true);
  const currentOffer = parseConnectionOfferFromUrl(pairing.url);
  assert.equal(currentOffer.serverId, instance.serverId);
  assert.equal(currentOffer.daemonPublicKeyB64, JSON.parse(await readFile(path.join(home, 'daemon-keypair.json'), 'utf8')).publicKeyB64);
  assert.equal(currentOffer.minimumSecurityMode, 'protected');
  assert.equal(currentOffer.relay.useTls, true);

  wss = new WebSocketServer({server: tlsServer});
  const identity = JSON.parse(await readFile(path.join(home, 'daemon-keypair.json'), 'utf8'));
  let negotiatedMode;
  let bridgeFailure;
  const binary = value => value.buffer.slice(value.byteOffset, value.byteOffset + value.byteLength);
  let leakedAuth = false;
  let protectedConnections = 0;
  wss.on('connection', async (socket, req) => {
    if (req.headers.authorization || req.headers['sec-websocket-protocol'] || req.url.includes(password)) leakedAuth = true;
    sockets.add(socket);
    let plain;
    let channel;
    const queue = [];
    const transport = {
      send: data => socket.send(data),
      close: (code, reason) => socket.close(code, reason),
      onmessage: null, onclose: null, onerror: null,
    };
    socket.on('message', (data, isBinary) => transport.onmessage?.({data: isBinary ? binary(data) : data.toString(), isBinary}));
    socket.on('close', (code, reason) => { transport.onclose?.(code, reason.toString()); plain?.terminate(); });
    socket.on('error', error => transport.onerror?.(error));
    try {
      channel = await openDaemonSecureChannel(transport, {
        daemonKeyPair: {publicKey: importPublicKey(identity.publicKeyB64), secretKey: importSecretKey(identity.secretKeyB64)},
        minimumMode: 'protected',
        events: {
          onmessage: data => {
            if (plain?.readyState === WebSocket.OPEN) plain.send(data);
            else queue.push(data);
          },
          onerror: error => { bridgeFailure = error; },
        },
      });
      negotiatedMode = channel.securityMode();
      if (negotiatedMode === 'protected') protectedConnections++;
      plain = new WebSocket('ws://' + instance.listen + '/ws');
      sockets.add(plain);
      plain.on('open', () => { for (const frame of queue.splice(0)) plain.send(frame); });
      plain.on('message', (data, isBinary) => channel.send(isBinary ? binary(data) : data.toString()).catch(error => { bridgeFailure = error; }));
      plain.on('error', error => { bridgeFailure = error; socket.close(); });
      plain.on('close', () => channel.close());
    } catch (error) {
      bridgeFailure = error;
      socket.close();
    }
  });
  const offer = currentOffer;
  assert.equal(offer.relay.endpoint, config.daemon.relay.publicEndpoint);
  const agent = new Agent({ca: cert});
  t.after(() => agent.destroy());
  const client = createHostClient(serializeRelayConnectionUri({offer}), {
    ...options, clientId: 'v3-protected-integration', password,
    webSocketAgent: () => agent,
  });
  clients.push(client);
  await client.connect();
  const relayStatus = await client.getDaemonStatus({includeProviders: false, timeout: 5000});
  assert.equal(bridgeFailure, undefined);
  assert.equal(negotiatedMode, 'protected');
  assert.equal(relayStatus.serverId, instance.serverId);
  assert.equal(relayStatus.passwordConfigured, true);
  assert.equal(relayStatus.passwordManagedByEnv, true);
  assert.equal(client.getLastServerInfoMessage().version, status.version);
  const checker = fileURLToPath(new URL('../lib/relay-check.mjs', import.meta.url));
  const env = {
    HOME: root, PASEO_HOME: home, PASEO_RUNTIME_ROOT: root, PATH: process.env.PATH,
    TMPDIR: root, XDG_RUNTIME_DIR: runtime, NODE_EXTRA_CA_CERTS: path.join(root, 'tls.crt'),
  };
  const runCheck = () => promisify(execFile)(process.execPath, [checker], {cwd: root, env, timeout: 20000});
  const result = await runCheck();
  assert.match(result.stdout, /RELAY_OK/);
  assert.equal(protectedConnections, 2);
  assert.ok(!(result.stdout + result.stderr).includes(password), 'checker must keep password private');
  const wrongPassword = randomBytes(32).toString('hex');
  await writeFile(passwordFile, 'PASEO_PASSWORD=' + wrongPassword + '\n', {mode: 0o600});
  await assert.rejects(runCheck(), error => error.code === 1 && error.stderr.includes('RELAY_CHECK_FAILED')
    && !error.stderr.includes(wrongPassword) && !error.stderr.includes(password));
  assert.equal(protectedConnections, 3);
  assert.equal(leakedAuth, false);
  assert.ok(!privateLog.includes(password), 'daemon log must keep password private');
});
