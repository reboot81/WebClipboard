import * as C from './crypto.js';

const $ = id => document.getElementById(id);
const S = { config: null, active: false, stopped: true, ws: null, room: null, id: null,
  raw: null, key: null, kek: null, keks: new Map(), epoch: 1, revision: 0,
  dirty: false, pending: null, shared: '', hasContent: false, expires: null,
  sessionExpires: 0, phraseExpires: 0, pairing: null, attempts: new Map(),
  rotating: false, rotation: null, pendingRotation: null, acked: null,
  retry: 0, words: null, connectionGeneration: 0, pairBusy: false, disconnectPending: false };
let debounce;
let reconnectTimer;
let phraseTimer;
let serial = Promise.resolve();
const intelligence = [
  'Fienden lyssnar!', 'Fienden lägger pussel!', 'Fienden behöver inte veta allt – bara tillräckligt.',
  'En obetydlig detalj kan vara den saknade pusselbiten.', 'Det du säger kan bekräfta det fienden redan vet.',
  'Varje uppgift har ett underrättelsevärde.', 'Många små läckor blir en stor.', 'Tystnad är också ett försvar.',
  'Det du inte avslöjar måste fienden själv ta reda på.', 'Fienden samlar. Fienden jämför. Fienden drar slutsatser.',
  'Röj inte mer än uppgiften kräver.', 'Information är ammunition.', 'Tänk innan du talar. Tänk innan du delar.',
  'Fienden behöver bara lyckas en gång.', 'Det som aldrig samlas in kan aldrig läcka.',
  'Den säkraste hemligheten är den som aldrig lämnar dig.'
];
let intelligenceIndex = crypto.getRandomValues(new Uint32Array(1))[0] % intelligence.length;
const deviceInfo = async () => {
  const data = navigator.userAgentData;
  let browser = 'Okänd webbläsare';
  let os = navigator.platform || 'Okänt system';
  if (data) {
    browser = data.brands?.find(item => !/Not.?A.?Brand/i.test(item.brand))?.brand || browser;
    os = data.platform || os;
    try {
      const details = await data.getHighEntropyValues(['fullVersionList']);
      browser = details.fullVersionList?.find(item => !/Not.?A.?Brand/i.test(item.brand))?.brand || browser;
    } catch { /* Basic brand and platform are still useful. */ }
  } else {
    const ua = navigator.userAgent || '';
    const browserMatch = ua.match(/Edg(?:e|A|iOS)?\/([\d.]+)/) || ua.match(/OPR\/([\d.]+)/) || ua.match(/Chrome\/([\d.]+)/) || ua.match(/Firefox\/([\d.]+)/) || ua.match(/Version\/([\d.]+).*Safari/);
    const osMatch = ua.match(/Windows NT [\d.]+/) || ua.match(/Android [\d.]+/) || ua.match(/iPhone OS [\d_]+/) || ua.match(/Mac OS X [\d_.]+/) || ua.match(/Linux/);
    browser = browserMatch ? `${browserMatch[0].split('/')[0]} ${browserMatch[1]}` : browser;
    os = osMatch?.[0]?.replaceAll('_', '.') || os;
  }
  return { browser: String(browser).slice(0, 80), os: String(os).slice(0, 80) };
};
const formatTime = timestamp => timestamp ? new Date(timestamp * 1000).toLocaleString() : '—';
const error = message => { $('error').textContent = message; $('error').hidden = !message; };
const sync = message => { $('sync').textContent = message; };
const delay = ms => new Promise(resolve => setTimeout(resolve, ms));

async function api(path, data, token) {
  const headers = {};
  if (data !== undefined) headers['Content-Type'] = 'application/json';
  if (token) headers.Authorization = `Bearer ${token}`;
  const response = await fetch(path, { method: data === undefined ? 'GET' : 'POST', headers,
    body: data === undefined ? undefined : JSON.stringify(data), credentials: 'same-origin', cache: 'no-store', signal: AbortSignal.timeout(10000) });
  let result;
  try { result = await response.json(); } catch { result = {}; }
  if (!response.ok) {
    const failure = new Error(result.detail || `Request failed (${response.status})`);
    failure.status = response.status;
    throw failure;
  }
  return result;
}

function counts() {
  const text = $('clipboard').value;
  const bytes = C.utf8(text).length;
  $('count').textContent = `${text.length.toLocaleString()} characters · ${bytes.toLocaleString()} bytes`;
  if (bytes > (S.config?.maxBytes ?? Infinity)) error(`Text exceeds the ${(S.config.maxBytes / 1048576).toFixed(1)} MiB limit.`);
}
function showWorkspace() {
  $('role').textContent = S.config.role === 'owner' ? 'Owner' : `Guest · ${S.id.slice(0, 8)}`;
  $('locked').hidden = true;
  $('workspace').hidden = false;
  $('owner-panel').hidden = S.config.role !== 'owner';
  $('pair-details').open = true;
  S.active = true;
  S.stopped = false;
  S.disconnectPending = false;
  error('');
}
function clearSensitive() {
  S.raw?.fill(0);
  S.pendingRotation?.raw.fill(0);
  S.raw = S.key = S.kek = S.pairing = S.pendingRotation = null;
  S.keks.clear();
  S.attempts.clear();
  S.shared = '';
  S.pending = null;
  S.dirty = false;
  S.rotation = null;
  S.rotating = false;
  S.pairBusy = false;
  S.hasContent = false;
  S.expires = null;
  S.phraseExpires = 0;
  $('clipboard').value = '';
  $('phrase').value = '';
  $('pairing-words').textContent = '';
  $('devices').replaceChildren();
  $('conflict').hidden = true;
  counts();
}
function lock(message = 'Session locked. Reconnect explicitly to continue.') {
  S.stopped = true;
  S.active = false;
  S.connectionGeneration++;
  clearTimeout(debounce);
  clearTimeout(reconnectTimer);
  clearTimeout(phraseTimer);
  if (S.ws) { S.ws.onclose = null; S.ws.close(); S.ws = null; }
  clearSensitive();
  $('workspace').hidden = true;
  $('locked').hidden = false;
  $('clipboard').disabled = true;
  $('encryption').textContent = 'Locked';
  $('connection').textContent = 'Disconnected';
  $('instructions').textContent = message;
}

async function startOwner(reset = false) {
  if (S.disconnectPending) throw new Error('Complete pending revocation first.');
  $('owner-start').disabled = $('reset').disabled = true;
  try {
    const session = await api('/api/owner/start', { reset });
    clearSensitive();
    Object.assign(S, { room: session.room, id: session.id, epoch: session.epoch, revision: 0, sessionExpires: session.expires });
    S.raw = C.newKey();
    S.key = await C.importKey(S.raw);
    $('reset').hidden = true;
    showWorkspace();
    await connect();
  } catch (e) {
    if (e.status === 409) $('reset').hidden = false;
    throw e;
  } finally { $('owner-start').disabled = $('reset').disabled = false; }
}

async function generatePhrase() {
  if (S.stopped || S.config.role !== 'owner' || S.rotating || S.pairBusy) return;
  S.pairBusy = true;
  clearTimeout(phraseTimer);
  S.pairing = null;
  S.attempts.clear();
  $('pairing-words').textContent = 'Preparing phrase…';
  try {
    if (!S.words) {
      const response = await fetch('/static/eff_large_wordlist.txt', { cache: 'no-store' });
      if (!response.ok) throw new Error('Could not load EFF wordlist');
      S.words = (await response.text()).trim().split(/\r?\n/).map(line => line.split(/\s+/)[1]);
    }
    let password = C.phrase(S.words);
    const generation = crypto.randomUUID();
    const record = C.register(password, S.room, generation);
    const response = await api('/api/owner/pairing', { generation });
    if (S.stopped) return;
    S.pairing = record;
    S.phraseExpires = response.expires;
    $('pairing-words').textContent = password;
    $('copy-phrase').hidden = false;
    password = '';
    const link = `${S.config.guestOrigin}/?room=${encodeURIComponent(S.room)}`;
    $('guest-link').href = link;
    $('guest-link').textContent = link;
    phraseTimer = setTimeout(() => generatePhrase().catch(e => error(e.message)), Math.max(100, response.expires * 1000 - Date.now()));
  } finally { S.pairBusy = false; }
}

async function pairGuest(event) {
  event.preventDefault();
  if (S.disconnectPending) throw new Error('Complete pending revocation first.');
  $('pair-submit').disabled = true;
  error('');
  let password = C.normalizePhrase($('phrase').value);
  $('phrase').value = '';
  try {
    const start = C.guestStart(password);
    const room = new URL(location.href).searchParams.get('room');
    const attempt = await api('/api/pairing/start', { room, message: start.startLoginRequest });
    let sent = false;
    let kek;
    const device = await deviceInfo();
    while (Date.now() < attempt.expires * 1000) {
      const result = await api(`/api/pairing/${attempt.attempt}`, {}, attempt.token);
      if (result.status === 'rejected') throw new Error('Incorrect or expired pairing phrase');
      if (result.status === 'challenge' && !sent) {
        const finish = C.guestFinish(password, start.clientLoginState, result.message, attempt.room, attempt.generation);
        password = '';
        kek = await C.wrappingKey(finish.sessionKey, attempt.room, attempt.attempt, attempt.guest);
        await api(`/api/pairing/${attempt.attempt}/finish`, { message: finish.finishLoginRequest }, attempt.token);
        sent = true;
      }
      if (result.status === 'approved' && kek) {
        S.kek = kek;
        S.room = attempt.room;
        S.id = attempt.guest;
        S.epoch = result.wrappedKey.epoch;
        const raw = await C.unwrapKey(kek, result.wrappedKey, S.room, S.id);
        S.key = await C.importKey(raw);
        raw.fill(0);
        const info = await api('/api/session');
        S.sessionExpires = info.expires;
        S.revision = 0;
        showWorkspace();
        await connect();
        return;
      }
      await delay(1000);
    }
    throw new Error('Pairing timed out. Use the current four words.');
  } finally { password = ''; $('pair-submit').disabled = false; }
}

async function connect() {
  if (S.stopped) return;
  await api('/api/session');
  if (S.stopped) return;
  const generation = ++S.connectionGeneration;
  const ws = new WebSocket(`${location.protocol === 'https:' ? 'wss:' : 'ws:'}//${location.host}/ws`);
  ws.binaryType = 'arraybuffer';
  S.ws = ws;
  $('connection').textContent = 'Connecting…';
  ws.onopen = () => { S.retry = 0; $('connection').textContent = 'Connected'; };
  ws.onmessage = event => {
    serial = serial.then(async () => {
      if (generation !== S.connectionGeneration || S.stopped) return;
      let header, data;
      if (event.data instanceof ArrayBuffer) ({ header, data } = C.parseFrame(event.data));
      else header = JSON.parse(event.data);
      await handle(header, data);
    }).catch(e => {
      error(`Operation failed: ${e.message}`);
      sync('Not synchronized');
      $('clipboard').disabled = true;
    });
  };
  ws.onclose = event => {
    if (generation !== S.connectionGeneration || S.stopped) return;
    $('connection').textContent = 'Disconnected';
    $('clipboard').disabled = true;
    if (S.pending) { S.dirty = true; S.pending = null; }
    if (event.code === 4401 || Date.now() >= S.sessionExpires * 1000) {
      lock('Session expired or revoked. Pair again to reconnect.');
      return;
    }
    reconnectTimer = setTimeout(() => connect().catch(e => {
      if (e.status === 401) lock('Session expired or revoked.');
      else { error(e.message); ws.onclose({ code: 1006 }); }
    }), Math.min(15000, 1000 * 2 ** Math.min(S.retry++, 4)));
  };
}

async function handle(message, ciphertext) {
  switch (message.type) {
    case 'hello':
      S.sessionExpires = message.expires;
      if (S.config.role === 'owner' && S.pendingRotation) {
        if (S.pendingRotation.epoch === message.epoch) {
          S.raw?.fill(0);
          S.raw = S.pendingRotation.raw;
          S.key = S.pendingRotation.key;
          S.epoch = message.epoch;
          S.rotation = null;
        } else S.pendingRotation.raw.fill(0);
        S.pendingRotation = null;
      }
      if (S.config.role === 'guest' && message.wrappedKey && message.epoch > S.epoch) await receiveKey(message.wrappedKey);
      $('encryption').textContent = 'Key ready';
      break;
    case 'key': await receiveKey(message.wrappedKey); break;
    case 'state': await receiveState(message, ciphertext); break;
    case 'ack':
      S.acked = message.revision;
      if (S.pending?.request === message.request) {
        S.dirty = $('clipboard').value !== S.pending.text;
        S.pending = null;
      }
      break;
    case 'conflict':
      if (S.pendingRotation) {
        S.pendingRotation.raw.fill(0);
        S.pendingRotation = null;
      }
      if (S.pending) { S.dirty = true; S.pending = null; }
      if (S.dirty) $('conflict').hidden = false;
      sync('Conflict — choose a version');
      break;
    case 'rotation_pending':
      if (S.pendingRotation) {
        S.pendingRotation.raw.fill(0);
        S.pendingRotation = null;
      }
      S.rotating = true;
      S.pairing = null;
      S.attempts.clear();
      S.phraseExpires = 0;
      clearTimeout(phraseTimer);
      $('pairing-words').textContent = 'Waiting for key rotation…';
      $('copy-phrase').hidden = true;
      $('clipboard').disabled = true;
      sync('Rotating encryption key…');
      break;
    case 'rotate': S.rotation = message; await rotate(); break;
    case 'rotated':
      if (!S.pendingRotation || S.pendingRotation.epoch !== message.epoch) throw new Error('Unexpected key rotation');
      S.raw?.fill(0);
      S.raw = S.pendingRotation.raw;
      S.key = S.pendingRotation.key;
      S.epoch = message.epoch;
      S.pendingRotation = null;
      S.rotation = null;
      S.rotating = false;
      break;
    case 'pair_start': await challenge(message); break;
    case 'pair_finish': await approve(message); break;
    case 'paired':
      await generatePhrase();
      await devices();
      break;
    case 'pairing_expired': await generatePhrase(); break;
    case 'error':
      if (S.pending) { S.dirty = true; S.pending = null; }
      error(message.message);
      sync('Not synchronized');
      break;
  }
}

async function receiveKey(wrapped) {
  if (wrapped.epoch < S.epoch) throw new Error('Stale key');
  const generation = S.connectionGeneration;
  const raw = await C.unwrapKey(S.kek, wrapped, S.room, S.id);
  const key = await C.importKey(raw);
  if (S.stopped || generation !== S.connectionGeneration) { raw.fill(0); return; }
  S.key = key;
  raw.fill(0);
  S.epoch = wrapped.epoch;
  S.rotating = false;
  $('encryption').textContent = 'Key updated';
}

async function receiveState(message, ciphertext) {
  if (message.v !== 1 || message.room !== S.room || message.epoch !== S.epoch) throw new Error('Unexpected clipboard envelope');
  if (message.revision < S.revision) throw new Error('Stale clipboard revision');
  const oldRevision = S.revision;
  const connectionGeneration = S.connectionGeneration;
  let text = '';
  if (message.hasContent) {
    if (!ciphertext || ciphertext.length > S.config.maxBytes + 16) throw new Error('Invalid payload size');
    text = await C.decryptText(S.key, message.nonce, ciphertext, S.room, S.epoch);
    if (C.utf8(text).length > S.config.maxBytes) throw new Error('Plaintext size limit exceeded');
    $('encryption').textContent = 'Encrypted · verified';
  }
  if (S.stopped || connectionGeneration !== S.connectionGeneration) return;
  S.shared = text;
  S.hasContent = message.hasContent;
  S.expires = message.expires;
  S.revision = message.revision;
  S.rotating = Boolean(message.rotation);
  if (!message.hasContent) {
    $('clipboard').value = '';
    S.dirty = false;
    S.pending = null;
    $('conflict').hidden = true;
    sync('Clipboard empty');
  } else if (S.dirty && message.revision !== oldRevision && message.revision !== S.acked) {
    $('conflict').hidden = false;
    sync('Conflict — local text preserved');
  } else if (!S.dirty && !S.pending) {
    $('clipboard').value = text;
    $('conflict').hidden = true;
    sync('Synchronized');
  }
  S.acked = null;
  $('clipboard').disabled = S.rotating;
  counts();
  if (S.rotation && !S.pendingRotation) await rotate();
  if (!S.rotating && S.config.role === 'owner' && !S.pairing) await generatePhrase();
  if (S.dirty && $('conflict').hidden) schedule();
}

async function challenge(message) {
  if (!S.pairing || message.generation !== S.pairing.generation || Date.now() >= S.phraseExpires * 1000) return;
  try {
    const result = C.ownerChallenge(S.pairing, message.message);
    S.attempts.set(message.attempt, { state: result.serverLoginState, guest: message.guest, expires: Date.now() + 60000 });
    await api(`/api/owner/pairing/${message.attempt}`, { action: 'challenge', message: result.loginResponse });
  } catch {
    S.attempts.delete(message.attempt);
    await api(`/api/owner/pairing/${message.attempt}`, { action: 'reject' }).catch(() => {});
  }
}
async function approve(message) {
  const attempt = S.attempts.get(message.attempt);
  S.attempts.delete(message.attempt);
  if (!attempt || attempt.guest !== message.guest || Date.now() >= attempt.expires) return;
  try {
    const secret = C.ownerFinish(attempt.state, message.message);
    const kek = await C.wrappingKey(secret, S.room, message.attempt, message.guest);
    const wrappedKey = await C.wrapKey(kek, S.raw, S.room, message.guest, S.epoch);
    await api(`/api/owner/pairing/${message.attempt}`, { action: 'approve', wrappedKey, device: await deviceInfo() });
    if (S.stopped) return;
    S.keks.set(message.guest, kek);
    S.pairing = null;
    $('pairing-words').textContent = 'Phrase consumed';
    $('copy-phrase').hidden = true;
  } catch {
    await api(`/api/owner/pairing/${message.attempt}`, { action: 'reject' }).catch(() => {});
  }
}

async function rotate() {
  if (S.stopped || !S.rotation || S.pendingRotation || S.config.role !== 'owner') return;
  const rotation = S.rotation;
  const generation = S.connectionGeneration;
  const raw = C.newKey();
  const key = await C.importKey(raw);
  const keys = {};
  for (const device of rotation.devices) {
    const kek = S.keks.get(device.id);
    if (!kek) throw new Error('A device wrapping key is missing. Revoke that device or reset the clipboard.');
    keys[device.id] = await C.wrapKey(kek, raw, S.room, device.id, rotation.epoch);
  }
  const ids = new Set(rotation.devices.map(x => x.id));
  for (const id of S.keks.keys()) if (!ids.has(id)) S.keks.delete(id);
  if (S.stopped || generation !== S.connectionGeneration) { raw.fill(0); return; }
  const header = { type: 'rotate', v: 1, room: S.room, epoch: rotation.epoch, revision: S.revision, rotation: rotation.rotation, keys };
  S.pendingRotation = { raw, key, epoch: rotation.epoch };
  if (S.hasContent) {
    const sealed = await C.encryptText(key, S.shared, S.room, rotation.epoch);
    header.nonce = sealed.nonce;
    send(C.frame(header, sealed.data));
  } else send(header);
  await devices();
}

function send(value) {
  if (S.stopped || S.ws?.readyState !== WebSocket.OPEN) throw new Error('Not connected');
  S.ws.send(value instanceof Uint8Array ? value : JSON.stringify(value));
}
function schedule() { clearTimeout(debounce); debounce = setTimeout(() => flush().catch(e => error(e.message)), 350); }
async function flush() {
  if (S.stopped || !S.dirty || S.pending || S.rotating || !$('conflict').hidden || S.ws?.readyState !== WebSocket.OPEN) return;
  const text = $('clipboard').value;
  if (C.utf8(text).length > S.config.maxBytes) return;
  const request = crypto.randomUUID();
  const epoch = S.epoch, revision = S.revision, generation = S.connectionGeneration;
  S.pending = { text, request };
  sync('Encrypting…');
  try {
    const result = await C.encryptText(S.key, text, S.room, epoch);
    if (S.stopped || generation !== S.connectionGeneration || epoch !== S.epoch || S.rotating) { S.pending = null; return; }
    send(C.frame({ type: 'update', v: 1, room: S.room, epoch, revision, request, nonce: result.nonce }, result.data));
    $('encryption').textContent = 'Encrypted';
    sync('Awaiting synchronization…');
  } catch (e) { S.pending = null; throw e; }
}

async function devices() {
  if (S.config.role !== 'owner' || S.stopped) return;
  const list = await api('/api/owner/devices');
  $('devices').replaceChildren();
  if (!list.length) { const li = document.createElement('li'); li.textContent = 'No guests paired'; $('devices').append(li); }
  for (const device of list) {
    const li = document.createElement('li');
    li.className = 'device-row';
    const head = document.createElement('div'); head.className = 'device-head';
    const title = document.createElement('span');
    title.textContent = `${device.device?.os || 'Unknown OS'} · ${device.device?.browser || 'Unknown browser'}`;
    const role = document.createElement('span'); role.className = 'badge';
    role.textContent = device.role === 'owner' ? 'Owner' : 'Guest';
    head.append(title, role);
    const meta = document.createElement('div'); meta.className = 'device-meta';
    for (const value of [`Session ${device.id}`, `Connected ${formatTime(device.connectedAt)}`,
      `Last active ${formatTime(device.lastActivity)}`, `Expires ${formatTime(device.expires)}`,
      device.connected ? 'Online' : 'Offline']) {
      const item = document.createElement('span'); item.textContent = value; meta.append(item);
    }
    li.append(head, meta);
    if (device.role === 'guest') {
      const button = document.createElement('button'); button.textContent = 'Revoke'; button.className = 'secondary';
      button.onclick = () => api('/api/owner/revoke', { id: device.id }).then(devices).catch(e => error(e.message));
      li.append(button);
    }
    $('devices').append(li);
  }
}

async function disconnect() {
  S.disconnectPending = true;
  lock('Local text and keys cleared. Revoking this session…');
  try {
    await api('/api/disconnect', {});
    S.disconnectPending = false;
    $('retry-disconnect').hidden = true;
    $('instructions').textContent = 'Disconnected. Reconnect explicitly to continue.';
    error('');
  } catch (e) {
    if (e.status === 401) {
      S.disconnectPending = false;
      $('instructions').textContent = 'Session expired or already revoked.';
      $('retry-disconnect').hidden = true;
    } else {
      $('retry-disconnect').hidden = false;
      error('Local data cleared, but server revocation could not be confirmed. Retry when the connection is available; the session otherwise expires at its original deadline.');
    }
  }
}

function bind(id, callback) { $(id).onclick = event => { try { Promise.resolve(callback(event)).catch(e => error(e.message)); } catch (e) { error(e.message); } }; }
bind('owner-start', () => startOwner());
bind('security-info-button', event => { event.preventDefault(); $('security-info').showModal(); });
bind('security-close', () => $('security-info').close());
$('security-info').addEventListener('click', event => { if (event.target === $('security-info')) $('security-info').close(); });
bind('reset', () => startOwner(true));
bind('new-phrase', generatePhrase);
bind('disconnect', disconnect);
bind('retry-disconnect', disconnect);
bind('copy', async () => { await navigator.clipboard.writeText($('clipboard').value); $('copy').textContent = 'Copied'; setTimeout(() => { $('copy').textContent = 'Copy clipboard'; }, 1500); });
bind('copy-phrase', async () => { await navigator.clipboard.writeText($('pairing-words').textContent.trim()); $('copy-phrase').textContent = 'Copied'; setTimeout(() => { $('copy-phrase').textContent = 'Copy phrase'; }, 1500); });
$('pairing-words').addEventListener('click', () => { if ($('pairing-words').textContent.trim().split(/\s+/).length === 4) $('copy-phrase').click(); });
bind('clear', () => {
  if (S.pending || S.rotating) throw new Error('Wait for the current operation to finish.');
  clearTimeout(debounce);
  const request = crypto.randomUUID();
  send({ type: 'clear', v: 1, room: S.room, epoch: S.epoch, revision: S.revision, request });
  S.pending = { text: '', request };
  S.dirty = false;
  sync('Clearing shared text…');
});
bind('keep-local', () => { $('conflict').hidden = true; S.dirty = true; return flush(); });
bind('use-remote', () => { $('clipboard').value = S.shared; S.dirty = false; $('conflict').hidden = true; sync('Synchronized'); counts(); });
$('pair-form').onsubmit = event => pairGuest(event).catch(e => { error(e.message); $('pair-submit').disabled = false; });
$('clipboard').oninput = () => { S.dirty = true; sync('Local changes'); counts(); schedule(); };

$('intel-line').textContent = intelligence[intelligenceIndex];
setInterval(() => {
  intelligenceIndex = (intelligenceIndex + 1 + crypto.getRandomValues(new Uint32Array(1))[0] % (intelligence.length - 1)) % intelligence.length;
  $('intel-line').textContent = intelligence[intelligenceIndex];
}, 45000);
setInterval(() => {
  const now = Date.now() / 1000;
  $('pairing-time').textContent = S.phraseExpires > now ? `${Math.ceil(S.phraseExpires - now)}s remaining` : '';
  $('session-time').textContent = S.active ? `Session expires in ${Math.max(0, Math.ceil((S.sessionExpires - now) / 60))} minutes. It will not be extended.` : '';
  $('retention').textContent = S.expires ? `Clears in ${Math.max(0, Math.ceil(S.expires - now))}s` : 'No content stored';
  for (const [id, attempt] of S.attempts) if (attempt.expires <= Date.now()) S.attempts.delete(id);
  if (S.active && S.ws?.readyState === WebSocket.OPEN) api('/api/session').catch(() => {});
  if (S.active && S.sessionExpires <= now) lock('Session expired. Reconnect explicitly to continue.');
  if (S.expires && S.expires <= now) {
    S.shared = ''; S.expires = null; S.hasContent = false; S.dirty = false; S.pending = null;
    $('clipboard').value = ''; $('conflict').hidden = true; counts(); sync('Retention expired');
  }
}, 1000);
setInterval(() => { if (S.active) { devices().catch(() => {}); if (S.ws?.readyState === WebSocket.OPEN) send({ type: 'ping' }); } }, 25000);
window.addEventListener('offline', () => { if (S.active) S.ws?.close(); });
window.addEventListener('pagehide', () => { lock(); });
window.addEventListener('pageshow', event => { if (event.persisted) lock('Page restored without keys. Reconnect explicitly.'); });

try {
  await C.ready;
  S.config = await api('/api/config');
  $('role').textContent = S.config.role === 'owner' ? 'Owner' : 'Guest';
  $('pair-form').hidden = S.config.role !== 'guest';
  $('owner-start').hidden = S.config.role !== 'owner';
  if (S.config.role === 'guest') {
    try { await api('/api/session'); await api('/api/disconnect', {}); }
    catch (e) { if (e.status !== 401) { S.disconnectPending = true; $('retry-disconnect').hidden = false; error('A previous session could not be revoked. Retry before pairing.'); } }
  }
  if (S.config.role === 'owner') {
    $('welcome').textContent = 'Your private clipboard';
    $('instructions').textContent = 'Authenticated by Cloudflare Access. Open a clipboard to pair your other computers.';
  }
} catch (e) { error(`Cannot initialize: ${e.message}`); }
