// Check the real version endpoint, simulate GitHub, never install anything.
const assert = require('node:assert/strict');

async function testDialog(page, url) {
  let checks=0, installs=0;
  const current = (await (await fetch(url + '/api/version')).json()).current;
  const offer = {available:true, current, version:'99.0.1', sha256:'2'.repeat(64),
    notes:'<em>Release</em> · 演示', published:'2026-01-01'};
  const check = url + '/api/check-update';
  const install = url + '/api/install-update';
  await page.route(check, route => {
    assert.equal(route.request().method(), 'POST');
    assert.ok(route.request().headers()['x-filmset-update']);
    checks++;
    return route.fulfill({json:offer});
  });
  await page.route(install, route => {
    assert.equal(route.request().method(), 'POST');
    assert.deepEqual(route.request().postDataJSON(), {confirmed:true,version:offer.version,sha256:offer.sha256});
    installs++;
    return route.fulfill({json:{pending:offer.version, note:'已暂存'}});
  });
  const open = async () => {
    await page.click('button[data-update]:visible');
    await page.waitForSelector('#filmUpdate[open] .fuRun:visible');
  };
  await open();
  assert.equal(await page.locator('#filmUpdate .fuInfo').textContent(),offer.notes);
  assert.equal(await page.locator('#filmUpdate em').count(),0);
  await page.click('#filmUpdate .fuClose');
  assert.equal(installs,0);
  await open();
  await page.click('#filmUpdate .fuRun');
  await page.waitForFunction(() => document.querySelector('#filmUpdate .fuMessage').textContent.includes('已暂存'));
  assert.equal(installs,1);
  assert.equal(checks,2);
  await page.click('#filmUpdate .fuClose');
  await page.unroute(check);
  await page.unroute(install);
}
module.exports={testDialog};
