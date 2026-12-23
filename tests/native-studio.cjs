// End-to-end smoke test. Only create, run and remove a fresh built-in practice project.
const assert = require('node:assert/strict');
const { spawn } = require('node:child_process');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { chromium } = require('playwright');

const channel = process.argv[2] || 'chrome';
assert(['chrome', 'msedge'].includes(channel));
const entry = path.resolve(__dirname, '../plugins/filmset/launch.py');
const python = process.env.FILMSET_PYTHON || (process.platform === 'win32' ? 'python' : 'python3');
const parent = fs.realpathSync(os.tmpdir());
const scratch = fs.mkdtempSync(path.join(parent, 'filmset-studio-'));
const run = spawn(python, ['-B', entry, 'open', '--demo', 'native', '--no-browser',
                            '--workspace', path.join(scratch, '练习 空间')], {
  windowsHide: true, stdio: ['ignore', 'pipe', 'inherit'], cwd: scratch,
  env: { ...process.env, PYTHONUTF8: '1', PYTHONDONTWRITEBYTECODE: '1' }
});
let url, browser, page, startupLog = '';
const exited = new Promise(resolve => {
  run.once('error', () => resolve(1));
  run.once('close', resolve);
});
const ready = new Promise((resolve, reject) => {
  run.once('error', reject);
  run.once('exit', code => reject(new Error('Startup ' + code + ': ' + startupLog)));
  run.stdout.setEncoding('utf8');
  run.stdout.on('data', part => {
    startupLog += part;
    const m = startupLog.match(/http:\/\/127\.0\.0\.1:\d+(?=\s)/);
    if (m) resolve(m[0]);
  });
});

const state = async () => {
  const response = await fetch(url + '/api/state');
  assert(response.ok);
  return response.json();
};
const tab = name => page.click('button[data-tab="' + name + '"]:visible');

async function review() {
  const initial = await state();
  assert.equal(initial.shots.length, 3);
  assert.equal(initial.mixing.tracks.length, 3);
  assert(Math.abs(initial.total - 15) < .001);
  browser = await chromium.launch({channel, headless: true, args: ['--mute-audio', '--disable-background-networking']});
  page = await browser.newPage({viewport: {width: 1512, height: 944}, locale: 'zh-CN'});
  const errors = [];
  page.on('pageerror', e => errors.push(e.message));
  page.on('response', r => { if (r.status() >= 400) errors.push([r.status(), r.url()]); });
  await page.route(/^https?:/, r => r.request().url().startsWith(url + '/') ? r.continue() : r.abort());
  await page.goto(url + '/#review/02', {waitUntil: 'domcontentloaded'});
  await require('./update-dialog.cjs').testDialog(page, url);
  await tab('dubbing');
  await page.waitForSelector('#dubPlay:enabled');
  await tab('compare');
  await page.click('[data-do="trust"]');
  await page.waitForSelector('#modal[open]');
  const proposal = await page.innerText('#modal');
  assert(proposal.includes('original(n, p, dt)') && proposal.includes('level, _ = meter'));
  await page.click('#modal [data-do="confirm"]');
  await page.waitForSelector('#after', {timeout: 120000});
  await page.waitForFunction(() => ['before','after'].every(id => document.getElementById(id)?.readyState >= 2));
  const durations = await page.evaluate(() => ['before','after'].map(id => document.getElementById(id).duration));
  assert.deepEqual(durations, [5, 5]);
  assert.equal((await state()).current, initial.current);
  await tab('mix');
  await page.waitForSelector('#mixDesk');
  if (await page.locator('[data-mix="prepare"]').count()) await page.click('[data-mix="prepare"]');
  await page.waitForSelector('#mixPlay', {timeout: 90000});
  await page.waitForFunction(() => document.querySelector('#mixVideo').readyState >= 2);
  await page.click('[data-track="dew"]');
  await page.click('#mixPlay');
  await page.waitForFunction(() => !document.querySelector('#mixVideo').paused);
  await page.click('[data-track="orbit"]');
  await page.waitForFunction(() => document.querySelector('#mixVideo').currentTime > .8);
  await page.click('#mixPlay');
  await page.click('[data-track="none"]');
  await page.click('[data-track="mist"]');
  await page.evaluate(() => {
    const slider = document.querySelector('[data-gain="music"]');
    slider.value = '-18';
    slider.dispatchEvent(new Event('input', {bubbles: true}));
  });
  await page.click('[data-mix="credit"]');
  const credits = await page.innerText('#modal');
  assert.match(credits, /合成/);
  assert.doesNotMatch(credits, /undefined|CC BY/);
  await page.click('#modal [data-do="dismiss"]');
  await page.click('[data-mix="export"]');
  await page.waitForSelector('#mixDownload a', {timeout: 90000});
  const end = await state();
  assert.equal(end.current, initial.current);
  assert(end.mixing.cuts[0].exports.some(x => x.settings.music === -18 && x.settings.track === 'mist'));
  await require('./music-import.cjs').testImport(page, state);
  await tab('proofs');
  await page.waitForFunction(() => [...document.querySelectorAll('.samples img')].filter(el => el.naturalWidth > 0).length === 3);
  assert.deepEqual(errors, []);
}

async function stop() {
  if (!url || run.exitCode != null) return;
  for (;;) {
    const s = await state();
    if (s.job.phase !== 'running') {
      const reply = await fetch(url + '/api/shutdown', {
        method: 'POST', headers: {'Content-Type':'application/json', 'X-Filmset':s.nonce},
        body: JSON.stringify({rev:s.rev, confirmed:true})
      });
      assert(reply.ok, 'Could not stop test server');
      break;
    }
    await new Promise(resolve => setTimeout(resolve, 400));
  }
}

(async () => {
  try {
    url = await ready;
    await review();
  } catch (error) {
    if (page && !page.isClosed()) await page.screenshot({path: path.join(scratch, 'failed.png')}).catch(() => {});
    throw error;
  } finally {
    if (browser) await browser.close();
    try { await stop(); }
    catch (error) { if (run.exitCode == null) run.kill(); throw error; }
  }
  assert.equal(await exited, 0);
  const actual = fs.realpathSync(scratch);
  assert(path.dirname(actual) === parent && /^filmset-studio-[a-zA-Z0-9]+$/.test(path.basename(actual)));
  fs.rmSync(actual, {recursive: true, maxRetries: 3});
  console.log('Native practice, paired render, dubbing, three-track playback and export passed.');
})().catch(error => {
  console.error(error, '\nDiagnostics:', scratch);
  process.exitCode = 1;
});
