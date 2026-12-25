import { defineConfig } from '@playwright/test';
export default defineConfig({
  testDir: './tests', testMatch: '**/*.browser.js', timeout: 60000,
  expect: { timeout: 12000 }, workers: 1, fullyParallel: false,
  use: { ignoreHTTPSErrors: true, trace: 'off', screenshot: 'only-on-failure' },
  projects: [{ name: 'chromium', use: { browserName: 'chromium' } },
    { name: 'firefox', use: { browserName: 'firefox' } },
    { name: 'webkit', use: { browserName: 'webkit' } }],
  webServer: { command: `${process.platform === 'win32' ? '.venv\\Scripts\\python.exe' : '.venv/bin/python'} -m tests.browser_server`,
    port: 9443, timeout: 30000, reuseExistingServer: false },
});
