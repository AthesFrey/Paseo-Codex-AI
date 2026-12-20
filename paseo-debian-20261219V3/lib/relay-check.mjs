// Verify the current official owner IPC, pairing offer, password authentication,
// and protected TLS/E2EE Relay round trip. No model request is made.
import fs from 'node:fs';
import path from 'node:path';
import {createRequire} from 'node:module';
import {pathToFileURL} from 'node:url';
import {randomUUID} from 'node:crypto';
import {setTimeout as delay} from 'node:timers/promises';
import {errorLabel, stageHint} from './relay-diagnostics.mjs';

const noop = () => {};
let ownerClient;
let relayClient;
let stage = '加载运行时依赖';
const timer = setTimeout(() => {
  console.error(`RELAY_CHECK_FAILED：${stage}超时；${stageHint(stage)}。`);
  process.exit(1);
}, 45000);

function readJson(file) {
  const info = fs.lstatSync(file);
  if (!info.isFile()) throw new Error('required runtime JSON is not a regular file');
  return JSON.parse(fs.readFileSync(file, 'utf8'));
}

function readPassword(file) {
  const info = fs.lstatSync(file);
  if (!info.isFile() || info.uid !== process.getuid() || info.gid !== process.getgid()
    || (info.mode & 0o777) !== 0o600) {
    throw new Error('daemon password 文件权限错误');
  }
  const lines = fs.readFileSync(file, 'utf8').split(/\r?\n/);
  if (lines.at(-1) === '') lines.pop();
  if (lines.length !== 1 || !lines[0].startsWith('PASEO_PASSWORD=')) {
    throw new Error('daemon password 文件格式错误');
  }
  const password = lines[0].slice('PASEO_PASSWORD='.length);
  if (!/^[0-9a-f]{64}$/.test(password)) {
    throw new Error('daemon password 文件内容无效');
  }
  return password;
}

function readReadyPid(home) {
  const pidPath = path.join(home, 'paseo.pid');
  if (!fs.existsSync(pidPath)) {
    const error = new Error('paseo.pid 不存在');
    error.code = 'DAEMON_NOT_RUNNING';
    throw error;
  }
  const instance = readJson(pidPath);
  if (!instance || typeof instance !== 'object' || Array.isArray(instance)) {
    throw new Error('paseo.pid 格式错误');
  }
  if (typeof instance.ownerEndpoint !== 'string' || !path.isAbsolute(instance.ownerEndpoint)) {
    const error = new Error('paseo.pid 缺少当前 daemon ownerEndpoint');
    error.code = 'DAEMON_NOT_READY';
    throw error;
  }
  if (typeof instance.listen !== 'string' || !instance.listen
    || typeof instance.serverId !== 'string' || !instance.serverId) {
    const error = new Error('paseo.pid 尚未发布完整 daemon 身份');
    error.code = 'DAEMON_NOT_READY';
    throw error;
  }
  return instance;
}

async function waitForReadyPid(home, timeoutMs = 20000) {
  const deadline = Date.now() + timeoutMs;
  let lastError;
  while (Date.now() < deadline) {
    try {
      return readReadyPid(home);
    } catch (error) {
      if (!['DAEMON_NOT_RUNNING', 'DAEMON_NOT_READY'].includes(error?.code)) throw error;
      lastError = error;
      await delay(Math.min(250, Math.max(1, deadline - Date.now())));
    }
  }
  throw lastError ?? new Error('Daemon readiness timed out');
}

function ownerConnection(endpoint) {
  const run = process.env.XDG_RUNTIME_DIR;
  if (!run || !path.isAbsolute(run) || path.dirname(endpoint) !== path.join(run, 'paseo')) {
    throw Error('owner IPC endpoint is outside XDG_RUNTIME_DIR/paseo');
  }
  for (const dir of [run, path.dirname(endpoint)]) {
    const info = fs.lstatSync(dir);
    if (!info.isDirectory() || info.uid !== process.getuid() || (info.mode & 0o777) !== 0o700) {
      throw Error('owner IPC directory is not private');
    }
  }
  const info = fs.lstatSync(endpoint);
  if (!info.isSocket() || info.uid !== process.getuid() || (info.mode & 0o777) !== 0o600) {
    throw Error('owner IPC socket is not private');
  }
  return `unix://${endpoint}`;
}

try {
  const runtimeRoot = process.env.PASEO_RUNTIME_ROOT || '/srv/paseo/runtime';
  if (!path.isAbsolute(runtimeRoot)) throw Error('PASEO_RUNTIME_ROOT must be absolute');
  const home = process.env.PASEO_HOME || '/srv/paseo/.paseo';
  const cliPackagePath = path.join(runtimeRoot, 'apps/node_modules/@getpaseo/cli/package.json');
  const require = createRequire(pathToFileURL(cliPackagePath));
  const {version: cliVersion} = readJson(cliPackagePath);
  const {createHostClient, parseHostTarget} = await import(pathToFileURL(require.resolve('@getpaseo/client/node')).href);
  const {parseConnectionOfferFromUrl} = await import(pathToFileURL(
    require.resolve('@getpaseo/protocol/connection-offer-wire'),
  ).href);
  const {serializeRelayConnectionUri} = await import(pathToFileURL(
    require.resolve('@getpaseo/protocol/daemon-endpoints'),
  ).href);

  stage = '读取配置与 daemon 身份';
  const config = readJson(path.join(home, 'config.json'));
  const daemon = config?.daemon;
  const relay = daemon?.relay;
  if (relay?.enabled !== true || relay.useTls !== true || relay.publicUseTls !== true
    || relay.requireProtectedSecurity !== true) {
    throw Error('Relay TLS/protected security config');
  }
  const localListen = daemon?.listen;
  if (typeof localListen !== 'string' || !localListen) throw Error('Daemon listen address is missing');
  const serverId = fs.readFileSync(path.join(home, 'server-id'), 'utf8').trim();
  const daemonPublicKeyB64 = readJson(path.join(home, 'daemon-keypair.json')).publicKeyB64;
  if (!serverId || typeof daemonPublicKeyB64 !== 'string' || !daemonPublicKeyB64) {
    throw Error('Daemon identity files are incomplete');
  }
  const password = readPassword(path.join(home, 'daemon-password.env'));
  const activeInstance = await waitForReadyPid(home);
  if (activeInstance.listen !== localListen || activeInstance.serverId !== serverId) {
    const error = new Error('Active daemon identity does not match the configured Paseo home');
    error.code = 'LOCAL_DAEMON_IDENTITY_MISMATCH';
    throw error;
  }

  stage = 'owner IPC 状态与 pairing offer';
  ownerClient = createHostClient(ownerConnection(activeInstance.ownerEndpoint), {
    clientId: `paseo-debian-owner-check-${randomUUID()}`,
    clientType: 'cli',
    appVersion: cliVersion,
    connectTimeoutMs: 15000,
    reconnect: {enabled: false},
    logger: {debug: noop, info: noop, warn: noop, error: noop},
  });
  await ownerClient.connect();
  const ownerStatus = await ownerClient.getDaemonStatus({timeout: 8000, includeProviders: false});
  if (ownerStatus.serverId !== serverId || ownerStatus.version !== cliVersion
    || ownerStatus.listen !== localListen
    || ownerStatus.passwordConfigured !== true
    || ownerStatus.passwordManagedByEnv !== true) {
    throw Error('owner IPC daemon status does not match the current protected configuration');
  }
  const pairing = await ownerClient.getDaemonPairingOffer({timeout: 8000});
  if (pairing?.relayEnabled !== true || typeof pairing.url !== 'string' || !pairing.url) {
    throw Error('Current daemon did not return a Relay pairing offer');
  }
  const offer = parseConnectionOfferFromUrl(pairing.url);
  if (!offer || offer.serverId !== serverId || offer.daemonPublicKeyB64 !== daemonPublicKeyB64
    || offer.minimumSecurityMode !== 'protected'
    || offer.relay.endpoint !== relay.publicEndpoint
    || offer.relay.useTls !== true) {
    throw Error('Relay pairing offer is incomplete or does not require protected TLS');
  }
  await ownerClient.close();
  ownerClient = undefined;

  stage = 'Relay E2EE 安全模式校验';
  // The host factory creates the encrypted transport from the offer. A second
  // e2ee wrapper would send another handshake inside the established channel.
  const relayConnection = serializeRelayConnectionUri({offer});
  const target = parseHostTarget(relayConnection);
  if (target.kind !== 'socket' || !target.url.startsWith('wss://')
    || target.offer?.minimumSecurityMode !== 'protected'
    || target.offer.daemonPublicKeyB64 !== daemonPublicKeyB64
    || target.offer.serverId !== serverId) {
    throw Error('Relay target does not enforce protected TLS/E2EE');
  }
  stage = 'Relay TLS/WebSocket 握手';
  relayClient = createHostClient(relayConnection, {
    clientId: `paseo-debian-relay-check-${randomUUID()}`,
    clientType: 'cli',
    appVersion: cliVersion,
    password,
    connectTimeoutMs: 15000,
    reconnect: {enabled: false},
    logger: {debug: noop, info: noop, warn: noop, error: noop},
  });
  await relayClient.connect();

  stage = 'Relay E2EE 安全模式校验';
  const serverInfo = relayClient.getLastServerInfoMessage();
  if (serverInfo?.features?.relayProtectedSecurity !== true) {
    throw Error('Relay daemon does not advertise protected endpoint security');
  }

  stage = 'Relay daemon 身份校验';
  if (serverInfo?.serverId !== serverId || serverInfo?.version !== cliVersion
    || serverInfo?.passwordConfigured !== true || serverInfo?.passwordManagedByEnv !== true) {
    throw Error('Relay returned a different or unprotected daemon identity');
  }

  stage = 'daemon 状态 RPC';
  const status = await relayClient.getDaemonStatus({timeout: 8000, includeProviders: false});
  if (status.serverId !== serverId || status.version !== cliVersion
    || status.listen !== localListen || status.passwordConfigured !== true
    || status.passwordManagedByEnv !== true) {
    throw Error('Relay daemon status does not match the protected local daemon');
  }
  console.log('RELAY_OK：已通过 owner IPC、password authenticated TLS/E2EE Relay 完成与当前 daemon 的状态请求。未调用模型 API。');
} catch (error) {
  console.error(`RELAY_CHECK_FAILED：${stage}未完成（${errorLabel(error)}）。${stageHint(stage, error)}。`);
  process.exitCode = 1;
} finally {
  if (ownerClient) await ownerClient.close().catch(noop);
  if (relayClient) await relayClient.close().catch(noop);
  clearTimeout(timer);
}
