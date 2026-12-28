const {test} = require('node:test');
const assert = require('node:assert/strict');
const path = require('node:path');
const {chromium} = require('playwright-core');

test('imported signal timing in Edge', async t => {
  const browser = await chromium.launch({channel: 'msedge'});
  t.after(() => browser.close());
  const page = await browser.newPage();
  await page.addScriptTag({path: path.resolve(__dirname, '../../tools/sandbox/signal_timing.js')});

  async function mount(green) {
    await page.evaluate(values => {
      const editor = signalTimingEditor('测试', {green: values, yellow: 2, all_red: 3},
        values.map((_, i) => String(i + 1)));
      document.body.replaceChildren(editor.panel);
      window.readPlan = () => editor.read();
    }, green);
  }
  const read = () => page.evaluate(() => window.readPlan());
  const field = name => page.getByLabel('测试 ' + name, {exact: true});

  await t.test('one approach keeps cycle and validates clearance', async () => {
    await mount([15]);
    await field('P1 红灯 / 秒').fill('5');
    assert.deepEqual(await read(), {green: [13], yellow: 2, all_red: 5});
    await field('P1 红灯 / 秒').fill('16');
    assert.equal(await read(), null);
    await field('P1 红灯 / 秒').fill('3');
    assert.deepEqual(await read(), {green: [15], yellow: 2, all_red: 3});
  });

  await t.test('three approaches conserve integer seconds at both limits', async () => {
    await mount([10, 20, 30]);
    for (const [cycle, expected] of [[30, 5], [915, 300]]) {
      await field('周期 / 秒').fill(String(cycle));
      assert.deepEqual(await read(), {green: Array(3).fill(expected), yellow: 2, all_red: 3});
    }
    await field('周期 / 秒').fill('916');
    assert.equal(await read(), null);
  });
});
