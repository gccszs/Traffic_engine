const assert = require('node:assert/strict');
const { spawn, spawnSync } = require('node:child_process');
const { mkdir, mkdtemp, rm } = require('node:fs/promises');
const os = require('node:os');
const path = require('node:path');
const readline = require('node:readline');
const { test } = require('node:test');
const { chromium } = require('playwright-core');

const root = path.resolve(__dirname, '../..');
const evidence = path.join(root, 'build', 'verification', 'browser');

test('sandbox browser workflow', {timeout: 150_000}, async () => {
  await mkdir(evidence, {recursive: true});
  const replayDir = await mkdtemp(path.join(os.tmpdir(), 'simengpi-browser-'));
  const args = ['-u', 'tools/sandbox_server.py', '--port', '0', '--replay-dir', replayDir];
  if (process.env.SIMENGPI_TEST_EXE) args.push('--exe', process.env.SIMENGPI_TEST_EXE);
  const server = spawn('python', args, {cwd: root, stdio: ['ignore', 'pipe', 'inherit']});
  let browser;
  let page;
  const pageErrors = [];
  try {
    const url = await new Promise((resolve, reject) => {
      const timer = setTimeout(() => reject(new Error('Sandbox startup timed out')), 25000);
      const lines = readline.createInterface({input: server.stdout});
      lines.on('line', line => {
        console.log(line);
        const match = /^Traffic sandbox: (http:\/\/127\.0\.0\.1:\d+\/)$/u.exec(line);
        if (match) {
          clearTimeout(timer);
          resolve(match[1]);
        }
      });
      server.once('error', error => { clearTimeout(timer); reject(error); });
      server.once('exit', code => { clearTimeout(timer); reject(new Error('Sandbox exited: ' + code)); });
    });

    browser = await chromium.launch({channel: 'msedge'});
    page = await browser.newPage({viewport: {width: 1100, height: 850}});
    page.setDefaultTimeout(12000);
    page.on('pageerror', error => pageErrors.push(error.message));
    const berlinRequests = [];
    page.on('request', request => {
      if (new URL(request.url()).pathname === '/api/roadnet/berlin') berlinRequests.push(request.url());
    });
    await page.route('**/*', route =>
      route.request().url().startsWith(url) ? route.continue() : route.abort());

    await page.goto(url);
    const click = selector => page.locator(selector).click();
    const state = () => page.evaluate(() => ({run: frame.run_id, step: frame.state.step, viewport}));
    await page.waitForFunction(() => !document.querySelector('#step').disabled);
    await click('#zoom-in');
    const starting = await state();
    await click('#run');
    await page.waitForFunction(() => frame.mode === 'running' && frame.state.step >= 2);
    await click('#skin-toggle');
    await click('button[data-skin="day"]');
    await page.keyboard.press('Escape');
    await click('#pause');
    await page.waitForFunction(() => !pending && frame.mode === 'paused');
    const paused = await state();
    assert.equal(paused.run, starting.run);
    assert.deepEqual(paused.viewport, starting.viewport);
    assert.ok(paused.step > starting.step);
    await page.reload();
    await page.waitForFunction(() => !document.querySelector('#step').disabled);
    assert.equal(await page.locator('html').getAttribute('data-skin'), 'day');

    await click('#map-drawer-toggle');
    assert.equal(await page.locator('#berlin-import, a[href="#berlin-import"]').count(), 0);
    assert.deepEqual(berlinRequests, []);
    assert.equal(await page.locator('#import-panel #osm-form').count(), 1);
    assert.equal(await page.locator('#import-panel #import-form').count(), 1);
    await click('#district-float');
    await click('#district-duboce');
    await page.locator('#district-result').waitFor({state: 'visible'});
    const bounds = () => page.locator('#district-bounds').inputValue();
    const before = await bounds();
    const box = await page.locator('#district-studio').boundingBox();
    const heading = await page.locator('#district-studio-title').boundingBox();
    await page.mouse.move(heading.x + heading.width / 2, heading.y + heading.height / 2);
    await page.mouse.down();
    await page.mouse.move(heading.x + heading.width / 2 + 50, heading.y + heading.height / 2 + 30, {steps: 6});
    await page.mouse.up();
    assert.equal((await page.locator('#district-studio').boundingBox()).x, box.x + 50);
    await click('#district-wide');
    assert.equal(await bounds(), before);
    assert.ok(await page.locator('#district-result').isVisible());
    await click('#district-wide');
    await click('#district-collapse');
    assert.equal(await bounds(), before);
    assert.ok(await page.locator('#district-result').isVisible());

    await click('#district-float');
    const handle = await page.locator('#district-box [data-corner="nw"]').boundingBox();
    await page.mouse.move(handle.x + handle.width / 2 - 14, handle.y + handle.height / 2);
    await page.mouse.down();
    await page.mouse.move(handle.x + handle.width / 2 + 1, handle.y + handle.height / 2 + 12, {steps: 5});
    await page.mouse.up();
    assert.notEqual(await bounds(), before);
    assert.equal(await page.locator('#district-result').isVisible(), false);
    await click('#district-duboce');
    await page.locator('#district-result').waitFor({state: 'visible'});

    await click('#district-quick');
    await page.waitForFunction(() => !pending && frame.mode === 'running' && frame.state.generated_vehicles > 0,
      null, {timeout: 45000});
    await click('#pause');
    await page.waitForFunction(() => !pending && frame.mode === 'paused');
    const live = await state();
    await page.goto(url + 'api/replay.html');
    await page.waitForFunction(() => document.querySelector('#replay-return-direct').offsetWidth > 0);
    await click('#skin-toggle');
    await click('button[data-skin="iris"]');
    await page.keyboard.press('Escape');
    await click('#replay-return-direct');
    await page.waitForFunction(() => !document.querySelector('#step').disabled);
    assert.deepEqual((await state()).run, live.run);
    assert.equal((await state()).step, live.step);
    assert.deepEqual(pageErrors, []);
  } catch (error) {
    if (page) {
      await page.screenshot({path: path.join(evidence, 'failure.png'), fullPage: true, timeout: 5000})
        .catch(screenshotError => console.error(screenshotError));
    }
    throw error;
  } finally {
    await browser?.close();
    if (server.pid && server.exitCode === null) {
      if (process.platform === 'win32') spawnSync('taskkill', ['/pid', String(server.pid), '/t', '/f']);
      else server.kill();
    }
    await rm(replayDir, {recursive: true, force: true, maxRetries: 5, retryDelay: 100});
  }
});
