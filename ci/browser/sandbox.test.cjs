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
    // The button is initially enabled in HTML, before the first state request finishes.
    const waitForLiveFrame = () => page.waitForFunction(() =>
      typeof frame !== 'undefined' && frame?.state && document.querySelector('#step:enabled') !== null);
    await waitForLiveFrame();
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
    await waitForLiveFrame();
    assert.equal(await page.locator('html').getAttribute('data-skin'), 'day');

    await click('#map-drawer-toggle');
    assert.equal(await page.locator('#berlin-import, a[href="#berlin-import"]').count(), 0);
    assert.deepEqual(berlinRequests, []);
    assert.equal(await page.locator('#import-panel #osm-form').count(), 1);
    assert.equal(await page.locator('#import-panel #import-form').count(), 1);
    await click('#district-float');
    await click('#district-duboce');
    await page.locator('#district-types[open]').waitFor();
    assert.equal(await page.locator('#district-types-roads input').count(), 7);
    assert.ok(await page.locator('#district-types-run').isHidden());
    await click('#district-types-none');
    assert.ok(await page.locator('#district-types-preview').isDisabled());
    await click('#district-types-all');
    await click('#district-types-preview');
    await page.locator('#district-result').waitFor({state: 'visible'});
    assert.match(await page.locator('#district-summary').innerText(), /47 段道路/u);
    assert.equal(await page.locator('#district-completed').innerText(), '原路补全 13');
    assert.ok(await page.locator('#district-truncated').isHidden());
    const row = page.locator('#district-routes > div').filter({hasText: '入 R4 ·'}).first();
    await row.locator('summary').click();
    const choices = row.getByRole('checkbox');
    assert.equal(await choices.count(), 4);
    assert.ok(await choices.first().isChecked());
    await choices.first().uncheck();
    assert.ok(await row.getByRole('spinbutton').isDisabled());
    await choices.nth(1).check();
    await choices.nth(2).check();
    assert.match(await row.locator('summary').innerText(), /2\/3/u);
    assert.equal(await row.getByRole('spinbutton').inputValue(), '6');
    await choices.first().check();
    await row.locator('summary').click();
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
    await click('#district-edit-types');
    await click('#district-types-none');
    await click('#district-types input[value="secondary"]');
    await click('#district-types input[value="tertiary"]');
    await click('#district-types-preview');
    await page.locator('#district-summary').filter({hasText: '13 段道路'}).waitFor();
    await click('#district-left');
    await page.locator('#district-result').waitFor({state:'visible'});
    await click('#district-edit-types');
    assert.equal(await page.locator('#district-types input:checked').count(), 2);
    await click('#district-types-all');
    await page.keyboard.press('Escape');
    await page.locator('#district-types').waitFor({state:'hidden'});
    assert.match(await page.locator('#district-summary').innerText(), /13 段道路/u);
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
    await page.locator('#district-types[open]').waitFor();
    await page.keyboard.press('Escape');
    await page.locator('#district-types').waitFor({state:'hidden'});
    await page.locator('#district-quick:enabled').waitFor();
    assert.equal(await page.locator('#district-result').isVisible(), false);
    assert.equal((await state()).run, paused.run);

    await click('#district-quick');
    await click('#district-types-main');
    assert.equal(await page.locator('#district-types input[value="service"]').isChecked(), false);
    assert.equal(await page.locator('#district-types input[value="residential"]').isChecked(), false);
    await click('#district-types-run');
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
    await waitForLiveFrame();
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
