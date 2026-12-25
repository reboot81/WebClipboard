import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import * as C from '../frontend/src/crypto.js';
await C.ready;
const words = (await readFile(new URL('../frontend/static/eff_large_wordlist.txt', import.meta.url), 'utf8')).trim().split(/\r?\n/).map(x => x.split(/\s+/)[1]);

test('EFF phrase has four words from the complete local wordlist', () => {
  assert.equal(words.length, 7776);
  assert.equal(new Set(words).size, 7776);
  for (let i = 0; i < 50; i++) {
    const phrase = C.phrase(words).split(' ');
    assert.equal(phrase.length, 4);
    assert.ok(phrase.every(word => words.includes(word)));
  }
  assert.equal(C.normalizePhrase('  AMPLE\tAPPLE  APRON\nARMOR '), 'ample apple apron armor');
  assert.throws(() => C.normalizePhrase('one two three'));
});

test('OPAQUE pairing authenticates both peers and wraps a clipboard key', async () => {
  const password = C.phrase(words), room = 'room-one', generation = crypto.randomUUID();
  const record = C.register(password, room, generation);
  const guest = C.guestStart(password);
  const challenge = C.ownerChallenge(record, guest.startLoginRequest);
  const finish = C.guestFinish(password, guest.clientLoginState, challenge.loginResponse, room, generation);
  const ownerSecret = C.ownerFinish(challenge.serverLoginState, finish.finishLoginRequest);
  assert.equal(ownerSecret, finish.sessionKey);
  const ownerKey = await C.wrappingKey(ownerSecret, room, 'attempt-one', 'guest-one');
  const guestKey = await C.wrappingKey(finish.sessionKey, room, 'attempt-one', 'guest-one');
  const raw = C.newKey();
  const wrapped = await C.wrapKey(ownerKey, raw, room, 'guest-one', 1);
  assert.deepEqual(await C.unwrapKey(guestKey, wrapped, room, 'guest-one'), raw);
  await assert.rejects(C.unwrapKey(guestKey, wrapped, room, 'guest-two'));
  await assert.rejects(C.unwrapKey(guestKey, { ...wrapped, epoch: 2 }, room, 'guest-one'));
});

test('incorrect pairing phrase and mismatched identity fail', () => {
  const password = C.phrase(words), room = 'room', generation = crypto.randomUUID();
  const record = C.register(password, room, generation);
  const wrong = C.phrase(words);
  const guest = C.guestStart(wrong);
  const challenge = C.ownerChallenge(record, guest.startLoginRequest);
  assert.throws(() => C.guestFinish(wrong, guest.clientLoginState, challenge.loginResponse, room, generation));
  const valid = C.guestStart(password);
  const response = C.ownerChallenge(record, valid.startLoginRequest);
  assert.throws(() => C.guestFinish(password, valid.clientLoginState, response.loginResponse, 'another-room', generation));
});

test('AES-GCM preserves UTF-8 and rejects modified or wrongly bound envelopes', async () => {
  const key = await C.importKey(C.newKey());
  const text = '\tåäö 🌍\r\n  const x = "<script>";\n';
  const encrypted = await C.encryptText(key, text, 'room', 1);
  assert.equal(await C.decryptText(key, encrypted.nonce, encrypted.data, 'room', 1), text);
  const other = await C.encryptText(key, text, 'room', 1);
  assert.notEqual(encrypted.nonce, other.nonce);
  await assert.rejects(C.decryptText(key, encrypted.nonce, encrypted.data, 'other-room', 1));
  await assert.rejects(C.decryptText(key, encrypted.nonce, encrypted.data, 'room', 2));
  encrypted.data[0] ^= 1;
  await assert.rejects(C.decryptText(key, encrypted.nonce, encrypted.data, 'room', 1));
});

test('10 MiB plaintext survives binary framing and encryption', async () => {
  const key = await C.importKey(C.newKey());
  const text = 'x'.repeat(10 * 1024 * 1024);
  const encrypted = await C.encryptText(key, text, 'room', 7);
  const wire = C.frame({ v: 1, room: 'room', epoch: 7, nonce: encrypted.nonce }, encrypted.data);
  const parsed = C.parseFrame(wire.buffer);
  assert.equal(await C.decryptText(key, parsed.header.nonce, parsed.data, 'room', 7), text);
});
