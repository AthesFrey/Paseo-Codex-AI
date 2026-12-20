import assert from 'node:assert/strict';
import {spawnSync} from 'node:child_process';
import {createServer} from 'node:net';
import {chmod, mkdir, mkdtemp, rm, writeFile} from 'node:fs/promises';
import os from 'node:os';
import path from 'node:path';
import test from 'node:test';
import {fileURLToPath} from 'node:url';

const kitRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const relayChecker = path.join(kitRoot, 'lib/relay-check.mjs');
const fakeVersion = '0.22.0';
const serverId = 'server-test';
const publicKey = Buffer.from('paseo-test-public-key').toString('base64');

test('relay checker completes owner, password and protected Relay status flow', async t => {
  const temporaryRoot = await mkdtemp(path.join(process.env.TMPDIR || os.tmpdir(), 'paseo-relay-flow-'));
  t.after(() => rm(temporaryRoot, {recursive: true, force: true}));

  const home = path.join(temporaryRoot, 'paseo-home');
  const runtimeRoot = path.join(temporaryRoot, 'runtime');
  const socketRoot = path.join(temporaryRoot, 'run');
  const socketDir = path.join(socketRoot, 'paseo');
  const ownerEndpoint = path.join(socketDir, 'check.sock');
  await mkdir(socketDir, {recursive: true, mode: 0o700});
  const listener = createServer();
  await new Promise(resolve => listener.listen(ownerEndpoint, resolve));
  t.after(() => listener.close());
  await chmod(ownerEndpoint, 0o600);
  const modules = path.join(runtimeRoot, 'apps/node_modules/@getpaseo');
  const cli = path.join(modules, 'cli');
  const client = path.join(modules, 'client');
  const protocol = path.join(modules, 'protocol');
  await Promise.all([
    mkdir(home, {recursive: true}),
    mkdir(path.join(cli), {recursive: true}),
    mkdir(path.join(client, 'node'), {recursive: true}),
    mkdir(protocol, {recursive: true}),
  ]);

  const daemonStatus = {
    serverId,
    version: fakeVersion,
    listen: '127.0.0.1:6767',
    passwordConfigured: true,
    passwordManagedByEnv: true,
    features: {relayProtectedSecurity: true},
  };
  const pairingOffer = {
    serverId,
    daemonPublicKeyB64: publicKey,
    minimumSecurityMode: 'protected',
    relay: {endpoint: 'relay.example.test:443', useTls: true, routeId: 'route-test'},
    v: 3,
  };

  await writeFile(path.join(cli, 'package.json'), JSON.stringify({name: '@getpaseo/cli', version: fakeVersion}));
  await writeFile(path.join(client, 'package.json'), JSON.stringify({
    name: '@getpaseo/client',
    type: 'module',
    exports: {'./node': './node/index.js'},
  }));
  await writeFile(path.join(client, 'node/index.js'), [
    'const daemonStatus = ' + JSON.stringify(daemonStatus) + ';',
    'export function parseHostTarget() { return {kind: "socket", url: "wss://relay.example.test/", offer: ' + JSON.stringify(pairingOffer) + '}; }',
    'const pairing = {relayEnabled: true, url: "https://pair.example.test/offer"};',
    'export function createHostClient(connection, config) {',
    '  const owner = connection.startsWith("unix://");',
    '  if (!owner && (!connection.startsWith("relay://") || !/^[0-9a-f]{64}$/.test(config.password || "") || config.e2ee)) {',
    '    throw new Error("password or security mode missing");',
    '  }',
    '  return {',
    '    async connect() {},',
    '    async close() {},',
    '    async getDaemonStatus() { return daemonStatus; },',
    '    async getDaemonPairingOffer() { return pairing; },',
    '    getLastServerInfoMessage() { return daemonStatus; },',
    '  };',
    '}',
  ].join('\n'));
  await writeFile(path.join(protocol, 'package.json'), JSON.stringify({
    name: '@getpaseo/protocol',
    type: 'module',
    exports: {
      './connection-offer-wire': './connection-offer-wire.js',
      './daemon-endpoints': './daemon-endpoints.js',
    },
  }));
  await writeFile(path.join(protocol, 'connection-offer-wire.js'),
    'export function parseConnectionOfferFromUrl() { return ' + JSON.stringify(pairingOffer) + '; }');
  await writeFile(path.join(protocol, 'daemon-endpoints.js'),
    'export function serializeRelayConnectionUri({offer}) { if (offer.minimumSecurityMode !== "protected") throw Error("security floor missing"); return "relay://relay.example.test/offer"; }');

  await writeFile(path.join(home, 'config.json'), JSON.stringify({
    daemon: {
      listen: '127.0.0.1:6767',
      relay: {
        enabled: true,
        useTls: true,
        publicUseTls: true,
        publicEndpoint: 'relay.example.test:443',
        requireProtectedSecurity: true,
      },
    },
  }));
  await writeFile(path.join(home, 'server-id'), serverId + '\n');
  await writeFile(path.join(home, 'daemon-keypair.json'), JSON.stringify({publicKeyB64: publicKey}));
  await writeFile(path.join(home, 'paseo.pid'), JSON.stringify({
    ownerEndpoint,
    listen: '127.0.0.1:6767',
    serverId,
  }));
  const password = 'a'.repeat(64);
  const passwordFile = path.join(home, 'daemon-password.env');
  await writeFile(passwordFile, 'PASEO_PASSWORD=' + password + '\n', {mode: 0o600});
  await chmod(passwordFile, 0o600);

  const result = spawnSync(process.execPath, [relayChecker], {
    encoding: 'utf8',
    timeout: 10000,
    env: {
      HOME: home,
      PATH: process.env.PATH || '/usr/bin:/bin',
      PASEO_HOME: home,
      PASEO_RUNTIME_ROOT: runtimeRoot,
      XDG_RUNTIME_DIR: socketRoot,
      TMPDIR: temporaryRoot,
    },
  });
  assert.equal(result.error, undefined, result.error?.message);
  assert.equal(result.status, 0, result.stderr);
  assert.match(result.stdout, /RELAY_OK/);
  assert.doesNotMatch(result.stdout + result.stderr, new RegExp(password));
});
