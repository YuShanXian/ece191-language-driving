'use strict';
// Browser check of a running test server: the page loads, a direct command and a destination chosen from the list
// drive through the page's own queue and vehicle code, and the review subset opens. No language model is called.
//
//   1. start a server of your own on a spare port, with the map configured:
//        DEMO_PORT=8791 node sim/server.cjs
//   2. node sim/tests/browser/smoke.cjs            (ECE191_TEST_URL, default http://localhost:8791)
//
// Needs Playwright for Node (install it locally, or make an existing installation visible on NODE_PATH) and an
// installed browser channel (ECE191_BROWSER_CHANNEL, default msedge). Writes screenshots and a result file to the
// ignored folder sim/tests/results/browser-smoke.
const {chromium} = require('playwright');
const fs = require('node:fs/promises');
const path = require('node:path');
const assert = require('node:assert/strict');
const output = path.resolve(__dirname, '../results/browser-smoke');
const base = process.env.ECE191_TEST_URL || 'http://localhost:8791';
const place = process.env.ECE191_TEST_PLACE || 'Treasure Island';

(async () => {
  if (new URL(base).port === '8775') throw Error('Use a separate test server port, not the default demo port');
  await fs.mkdir(output, {recursive: true});
  const context = await chromium.launchPersistentContext(path.join(output, 'profile'), {
    channel: process.env.ECE191_BROWSER_CHANNEL || 'msedge', headless: true,
    viewport: {width: 1440, height: 1000},
  });
  const checks = [], errors = [];
  const ready = page => page.waitForFunction(() => /Map ready/.test(document.querySelector('#loading').textContent), undefined, {timeout: 120000});
  const rows = page => page.evaluate(() => [...document.querySelectorAll('#pipelineRows > *')].map(row => row.innerText.replace(/\s+/g, ' ')));
  // A queue row carries its status as a class; the steps listed inside a trip's row are not rows.
  const completed = (page, count, timeout) => page.waitForFunction(
    n => document.querySelectorAll('#pipelineRows > .row.completed').length >= n, count, {timeout});
  try {
    const health = await (await fetch(base + '/health')).json();
    assert.equal(health.status, 'ok');
    checks.push(`service answers: release ${health.release}, version ${health.version}`);

    const page = await context.newPage();
    page.on('pageerror', error => errors.push(error.message));
    await page.goto(base);
    await ready(page);
    assert.match(await page.locator('#connection').innerText(), /Service connected/);
    checks.push('scene loads and service connects');

    // The start the page examples use: a six-lane road with a light ahead.
    await page.selectOption('#testStart', 'strip');
    await page.waitForTimeout(500);
    await ready(page);
    assert.match(await page.locator('#destinationCount').innerText(), /\d+ places/);
    checks.push('test start selected; destination list: ' + await page.locator('#destinationCount').innerText());

    await page.locator('#quickControls > summary').click();
    await page.locator('[data-action="lane_change_right"]').click();
    await completed(page, 1, 90000);
    checks.push('direct lane change completes: ' + (await rows(page))[0]);

    await page.locator('#destinations > summary').click();
    await page.locator('#destinationFilter').fill(place);
    const button = page.locator('button.destination', {has: page.locator('.destination-name', {hasText: new RegExp('^' + place + '$')})}).first();
    await button.click();
    await completed(page, 2, 420000);
    await page.waitForFunction(name => document.body.innerText.includes('Arrived at ' + name), place, {timeout: 30000});
    await page.screenshot({path: path.join(output, 'driving.png'), fullPage: true});
    checks.push(`trip from the destination list arrives: ${(await rows(page))[1]}`);

    assert.equal(await page.locator('#pipelineRows > .row').count(), 2);
    const state = await page.evaluate(() => document.querySelector('#state')?.innerText || '');
    assert.equal(state, 'Arrived at ' + place);
    checks.push('headline after the stop: ' + state.replace(/\s+/g, ' ').slice(0, 120));

    await page.goto(base + '/review');
    await page.locator('.case-item').first().waitFor();
    assert.equal(await page.locator('.case-item').count(), 6);
    assert.match(await page.locator('#caseTitle').innerText(), /Example/);
    await page.screenshot({path: path.join(output, 'review.png'), fullPage: true});
    checks.push('review subset and first replay load');
    assert.deepEqual(errors, []);
    checks.push('no browser page errors');
    const result = {passed: checks.length, failed: 0, checks};
    await fs.writeFile(path.join(output, 'result.json'), JSON.stringify(result, null, 2));
    console.log(JSON.stringify(result, null, 1));
  } finally {
    await context.close();
  }
})().catch(error => {console.error(error); process.exitCode = 1;});
