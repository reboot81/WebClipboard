import * as opaque from '@serenity-kit/opaque';

const encoder = new TextEncoder();
const decoder = new TextDecoder('utf-8', { fatal: true });
const stretching = { 'argon2id-custom': { memory: 65536, iterations: 3, parallelism: 1 } };
export const ready = opaque.ready;
export const utf8 = text => encoder.encode(text);
export const fromUtf8 = data => decoder.decode(data);
export const b64 = bytes => {
  let result = '';
  for (const byte of new Uint8Array(bytes)) result += String.fromCharCode(byte);
  return btoa(result);
};
export const unb64 = value => Uint8Array.from(atob(value.replace(/-/g, '+').replace(/_/g, '/')), c => c.charCodeAt(0));

export function phrase(words) {
  if (words.length !== 7776 || new Set(words).size !== 7776) throw new Error('Invalid EFF wordlist');
  const limit = Math.floor(2 ** 32 / words.length) * words.length;
  return Array.from({ length: 4 }, () => {
    let value;
    do { value = crypto.getRandomValues(new Uint32Array(1))[0]; } while (value >= limit);
    return words[value % words.length];
  }).join(' ');
}

export function normalizePhrase(value) {
  const result = value.trim().toLowerCase().split(/\s+/);
  if (result.length !== 4 || result.some(word => !/^[a-z]+$/.test(word))) throw new Error('Enter exactly four words');
  return result.join(' ');
}

const identifiers = (room, generation) => ({ server: `WebClipboard/v1/${room}`, client: generation });

export function register(password, room, generation) {
  const serverSetup = opaque.server.createSetup();
  const start = opaque.client.startRegistration({ password });
  const response = opaque.server.createRegistrationResponse({ serverSetup, userIdentifier: generation, registrationRequest: start.registrationRequest });
  const { registrationRecord } = opaque.client.finishRegistration({
    password, clientRegistrationState: start.clientRegistrationState,
    registrationResponse: response.registrationResponse, identifiers: identifiers(room, generation), keyStretching: stretching,
  });
  return { serverSetup, registrationRecord, room, generation };
}

export function ownerChallenge(record, startLoginRequest) {
  if (typeof startLoginRequest !== 'string' || startLoginRequest.length > 4096) throw new Error('Invalid request');
  return opaque.server.startLogin({ serverSetup: record.serverSetup, registrationRecord: record.registrationRecord,
    userIdentifier: record.generation, startLoginRequest, identifiers: identifiers(record.room, record.generation) });
}

export function ownerFinish(serverLoginState, finishLoginRequest) {
  if (typeof finishLoginRequest !== 'string' || finishLoginRequest.length > 4096) throw new Error('Invalid request');
  return opaque.server.finishLogin({ serverLoginState, finishLoginRequest }).sessionKey;
}

export const guestStart = password => opaque.client.startLogin({ password });
export function guestFinish(password, state, response, room, generation) {
  const result = opaque.client.finishLogin({ password, clientLoginState: state, loginResponse: response,
    identifiers: identifiers(room, generation), keyStretching: stretching });
  if (!result) throw new Error('Incorrect pairing phrase');
  return result;
}

export const newKey = () => crypto.getRandomValues(new Uint8Array(32));
export const importKey = raw => crypto.subtle.importKey('raw', raw, 'AES-GCM', false, ['encrypt', 'decrypt']);

export async function wrappingKey(sessionKey, room, attempt, guest) {
  const material = await crypto.subtle.importKey('raw', unb64(sessionKey), 'HKDF', false, ['deriveKey']);
  return crypto.subtle.deriveKey({ name: 'HKDF', hash: 'SHA-256', salt: utf8(room),
    info: utf8(JSON.stringify(['WebClipboard-wrap-v1', attempt, guest])) }, material,
    { name: 'AES-GCM', length: 256 }, false, ['encrypt', 'decrypt']);
}

async function seal(key, plaintext, additionalData) {
  const nonce = crypto.getRandomValues(new Uint8Array(12));
  const data = await crypto.subtle.encrypt({ name: 'AES-GCM', iv: nonce, additionalData: utf8(additionalData), tagLength: 128 }, key, plaintext);
  return { nonce: b64(nonce), data: new Uint8Array(data) };
}
async function open(key, nonce, data, additionalData) {
  return new Uint8Array(await crypto.subtle.decrypt({ name: 'AES-GCM', iv: unb64(nonce), additionalData: utf8(additionalData), tagLength: 128 }, key, data));
}
const wrapAAD = (room, guest, epoch) => JSON.stringify(['WebClipboard-key-v1', room, guest, epoch]);
export async function wrapKey(kek, raw, room, guest, epoch) {
  const result = await seal(kek, raw, wrapAAD(room, guest, epoch));
  return { nonce: result.nonce, data: b64(result.data), epoch };
}
export const unwrapKey = (kek, wrapped, room, guest) => open(kek, wrapped.nonce, unb64(wrapped.data), wrapAAD(room, guest, wrapped.epoch));
const contentAAD = (room, epoch) => JSON.stringify(['WebClipboard-content-v1', room, epoch]);
export const encryptText = (key, text, room, epoch) => seal(key, utf8(text), contentAAD(room, epoch));
export const decryptText = async (key, nonce, ciphertext, room, epoch) => fromUtf8(await open(key, nonce, ciphertext, contentAAD(room, epoch)));

export function frame(header, ciphertext) {
  const metadata = utf8(JSON.stringify(header));
  if (metadata.length > 4096) throw new Error('Envelope metadata too large');
  const data = new Uint8Array(4 + metadata.length + ciphertext.length);
  new DataView(data.buffer).setUint32(0, metadata.length);
  data.set(metadata, 4);
  data.set(ciphertext, 4 + metadata.length);
  return data;
}
export function parseFrame(buffer) {
  const bytes = new Uint8Array(buffer);
  if (bytes.length < 4) throw new Error('Invalid envelope');
  const length = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength).getUint32(0);
  if (length > 4096 || length + 4 > bytes.length) throw new Error('Invalid envelope');
  return { header: JSON.parse(fromUtf8(bytes.subarray(4, 4 + length))), data: bytes.subarray(4 + length) };
}
