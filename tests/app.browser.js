import { test, expect } from '@playwright/test';
import { readFile } from 'node:fs/promises';

function observe(page, transmitted) {
  page.on('request', request => { if (request.postData()) transmitted.push(request.postData()); });
  page.on('websocket', ws => ws.on('framesent', event => transmitted.push(event.payload.toString())));
}
async function owner(browser, transmitted = [], intercept) {
  const { token } = JSON.parse(await readFile('.test-runtime/auth.json', 'utf8'));
  const context = await browser.newContext({ ignoreHTTPSErrors: true, extraHTTPHeaders: { 'cf-access-jwt-assertion': token } });
  const page = await context.newPage();
  observe(page, transmitted);
  if (intercept) await page.routeWebSocket('**/ws', intercept);
  await page.goto('https://localhost:9443');
  await page.locator('#owner-start').click();
  await expect.poll(async () => (await page.locator('#workspace').isVisible()) || (await page.locator('#reset').isVisible())).toBeTruthy();
  if (await page.locator('#reset').isVisible()) await page.locator('#reset').click();
  await expect(page.locator('#clipboard')).toBeEnabled();
  await expect(page.locator('#pairing-words')).toHaveText(/^[a-z]+ [a-z]+ [a-z]+ [a-z]+$/);
  return { context, page };
}
async function guest(browser, ownerPage, transmitted = [], intercept) {
  const context = await browser.newContext({ ignoreHTTPSErrors: true, ...(browser.browserType().name() === 'chromium' ? { permissions: ['clipboard-write'] } : {}) });
  const page = await context.newPage();
  observe(page, transmitted);
  if (intercept) await page.routeWebSocket('**/ws', intercept);
  const phrase = await ownerPage.locator('#pairing-words').textContent();
  const link = await ownerPage.locator('#guest-link').getAttribute('href');
  await page.goto(link);
  await page.locator('#phrase').fill(phrase);
  await page.locator('#pair-submit').click();
  await expect(page.locator('#clipboard')).toBeEnabled();
  await expect(ownerPage.locator('#pairing-words')).not.toHaveText(phrase);
  return { context, page, phrase };
}

test('pair, synchronize, copy, clear, revoke and preserve another guest', async ({ browser }) => {
  const transmitted = [];
  const o = await owner(browser, transmitted);
  const a = await guest(browser, o.page, transmitted);
  const b = await guest(browser, o.page, transmitted);
  const text = '\tconst example = "åäö 🌍 <script>";\n  second line\n';
  await o.page.locator('#clipboard').fill(text);
  await expect(a.page.locator('#clipboard')).toHaveValue(text);
  await expect(b.page.locator('#clipboard')).toHaveValue(text);
  await expect(a.page.locator('#encryption')).toHaveText('Encrypted · verified');
  await a.page.bringToFront();
  await a.page.locator('#copy').click();
  await expect(a.page.locator('#error')).toHaveText('');
  await expect(a.page.locator('#copy')).toHaveText('Copied');
  const cookie = (await a.context.cookies()).find(c => c.name === '__Host-wc_session');
  expect(cookie.secure && cookie.httpOnly && cookie.sameSite === 'Strict').toBeTruthy();
  expect(cookie.expires).toBe(-1);
  await a.page.locator('#disconnect').click();
  await expect(a.page.locator('#workspace')).toBeHidden();
  await expect(o.page.locator('#clipboard')).toBeEnabled();
  await expect(b.page.locator('#clipboard')).toHaveValue(text);
  await o.page.locator('#clipboard').fill('after revocation');
  await expect(b.page.locator('#clipboard')).toHaveValue('after revocation');
  await expect(a.page.locator('#clipboard')).toHaveValue('');
  await b.page.locator('#clear').click();
  await expect(o.page.locator('#clipboard')).toHaveValue('');
  expect(transmitted.length).toBeGreaterThan(10);
  expect(transmitted.join('')).not.toContain(text);
  expect(transmitted.join('')).not.toContain(a.phrase);
  for (const page of [o.page, a.page, b.page]) {
    const storage = await page.evaluate(async () => ({ local: localStorage.length, session: sessionStorage.length,
      databases: indexedDB.databases ? (await indexedDB.databases()).length : 0, caches: (await caches.keys()).length }));
    expect(storage).toEqual({ local: 0, session: 0, databases: 0, caches: 0 });
  }
  await Promise.all([o.context.close(), a.context.close(), b.context.close()]);
});

test('wrong phrase fails and a consumed phrase cannot pair again', async ({ browser }) => {
  const o = await owner(browser);
  const context = await browser.newContext({ ignoreHTTPSErrors: true, ...(browser.browserType().name() === 'chromium' ? { permissions: ['clipboard-write'] } : {}) });
  const page = await context.newPage();
  await page.goto(await o.page.locator('#guest-link').getAttribute('href'));
  await page.locator('#phrase').fill('abacus abdomen abdominal abide');
  await page.locator('#pair-submit').click();
  await expect(page.locator('#error')).toContainText('pairing');
  await expect(page.locator('#workspace')).toBeHidden();
  const a = await guest(browser, o.page);
  await page.locator('#phrase').fill(a.phrase);
  await page.locator('#pair-submit').click();
  await expect(page.locator('#error')).toContainText('pairing');
  await Promise.all([o.context.close(), a.context.close(), context.close()]);
});

test('10 MiB payload and transient reconnect', async ({ browser, browserName }) => {
  test.skip(browserName !== 'chromium', 'Large payload exercised once; core protocol runs in all three engines.');
  const o = await owner(browser);
  const a = await guest(browser, o.page);
  const text = 'x'.repeat(10 * 1024 * 1024);
  await o.page.locator('#clipboard').fill(text);
  await expect.poll(async () => (await a.page.locator('#clipboard').inputValue()).length, { timeout: 20000 }).toBe(text.length);
  await a.context.setOffline(true);
  await expect(a.page.locator('#connection')).toHaveText('Disconnected', { timeout: 15000 });
  await a.context.setOffline(false);
  await expect(a.page.locator('#connection')).toHaveText('Connected', { timeout: 20000 });
  await o.page.locator('#clipboard').fill('after reconnect');
  await expect(a.page.locator('#clipboard')).toHaveValue('after reconnect');
  await Promise.all([o.context.close(), a.context.close()]);
});

test('retention clears every browser without reading extending it', async ({ browser, browserName }) => {
  test.skip(browserName !== 'chromium', 'Server retention tested once in a real browser.');
  const o = await owner(browser);
  const a = await guest(browser, o.page);
  await o.page.locator('#clipboard').fill('temporary clipboard');
  await expect(a.page.locator('#clipboard')).toHaveValue('temporary clipboard');
  await expect(a.page.locator('#clipboard')).toHaveValue('', { timeout: 35000 });
  await expect(o.page.locator('#clipboard')).toHaveValue('');
  await Promise.all([o.context.close(), a.context.close()]);
});

test('concurrent changes preserve local text until explicit resolution', async ({ browser, browserName }) => {
  test.skip(browserName !== 'chromium', 'Deterministic transport scheduling is exercised in Chromium.');
  const o = await owner(browser);
  let held = false;
  let outbound = [];
  let server;
  const a = await guest(browser, o.page, [], ws => {
    server = ws.connectToServer();
    ws.onMessage(message => { if (held) outbound.push(message); else server.send(message); });
    server.onMessage(message => ws.send(message));
  });
  await o.page.locator('#clipboard').fill('baseline');
  await expect(a.page.locator('#clipboard')).toHaveValue('baseline');
  held = true;
  await a.page.locator('#clipboard').fill('unsynchronized local draft');
  await expect.poll(() => outbound.length).toBeGreaterThan(0);
  await o.page.locator('#clipboard').fill('other device update');
  await expect(a.page.locator('#conflict')).toBeVisible();
  await expect(a.page.locator('#clipboard')).toHaveValue('unsynchronized local draft');
  held = false;
  for (const message of outbound) server.send(message);
  outbound = [];
  await expect(a.page.locator('#sync')).toHaveText('Conflict — local text preserved');
  await a.page.locator('#keep-local').click();
  await expect(o.page.locator('#clipboard')).toHaveValue('unsynchronized local draft');
  await Promise.all([o.context.close(), a.context.close()]);
});

test('explicit disconnect stays locked across network changes', async ({ browser, browserName }) => {
  test.skip(browserName !== 'chromium', 'Lifecycle regression exercised once.');
  const o = await owner(browser);
  const a = await guest(browser, o.page);
  await a.page.locator('#disconnect').click();
  await expect(a.page.locator('#instructions')).toContainText('Disconnected.');
  await a.context.setOffline(true);
  await a.context.setOffline(false);
  await o.page.locator('#clipboard').fill('future content');
  await expect(o.page.locator('#sync')).toHaveText('Synchronized');
  await expect(a.page.locator('#workspace')).toBeHidden();
  await expect(a.page.locator('#clipboard')).toHaveValue('');
  const response = await a.page.request.get('https://127.0.0.1:9443/api/session');
  expect(response.status()).toBe(401);
  await Promise.all([o.context.close(), a.context.close()]);
});

test('owner recovers when the rotation acknowledgement is lost', async ({ browser, browserName }) => {
  test.skip(browserName !== 'chromium', 'Deterministic network interruption exercised once.');
  let dropped = false;
  const o = await owner(browser, [], ws => {
    const server = ws.connectToServer();
    ws.onMessage(message => server.send(message));
    server.onMessage(message => {
      if (!dropped && typeof message === 'string' && JSON.parse(message).type === 'rotated') {
        dropped = true;
        server.close({ code: 1011, reason: 'Test interrupted acknowledgement' });
        ws.close({ code: 1011, reason: 'Test interrupted acknowledgement' });
      } else ws.send(message);
    });
  });
  const a = await guest(browser, o.page);
  const b = await guest(browser, o.page);
  await o.page.locator('#clipboard').fill('preserve through interrupted rotation');
  await expect(b.page.locator('#clipboard')).toHaveValue('preserve through interrupted rotation');
  await a.page.locator('#disconnect').click();
  await expect.poll(() => dropped).toBeTruthy();
  await expect(o.page.locator('#clipboard')).toBeEnabled();
  await o.page.locator('#clipboard').fill('new content after recovery');
  await expect(b.page.locator('#clipboard')).toHaveValue('new content after recovery');
  await Promise.all([o.context.close(), a.context.close(), b.context.close()]);
});

test('guest reload releases its old session and requires new pairing', async ({ browser, browserName }) => {
  test.skip(browserName !== 'chromium', 'Reload lifecycle exercised once.');
  const o = await owner(browser);
  const a = await guest(browser, o.page);
  await a.page.reload();
  await expect(a.page.locator('#pair-form')).toBeVisible();
  await expect(a.page.locator('#workspace')).toBeHidden();
  await expect.poll(async () => (await a.page.request.get('https://127.0.0.1:9443/api/session')).status()).toBe(401);
  await expect(o.page.locator('#clipboard')).toBeEnabled();
  await Promise.all([o.context.close(), a.context.close()]);
});
