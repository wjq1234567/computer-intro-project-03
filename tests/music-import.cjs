// Called inside the isolated native-studio browser test. No file or microphone input.
const assert = require('node:assert/strict');

function music(hz = 380) {
  const rate = 32000, n = rate * 2 + 820;
  const out = Buffer.alloc(44 + n * 2);
  out.write('RIFF');
  out.writeUInt32LE(out.length - 8, 4);
  out.write('WAVEfmt ', 8);
  out.writeUInt32LE(16, 16);
  out.writeUInt16LE(1, 20);
  out.writeUInt16LE(1, 22);
  out.writeUInt32LE(rate, 24);
  out.writeUInt32LE(2 * rate, 28);
  out.writeUInt16LE(2, 32);
  out.writeUInt16LE(16, 34);
  out.write('data', 36);
  out.writeUInt32LE(n * 2, 40);
  for (let i = 0; i < n; i++) {
    const t = i / rate;
    out.writeInt16LE(Math.round(6500 * Math.sin(2 * Math.PI * hz * t) *
        (.58 + .24 * Math.cos(20 * t) + .16 * Math.cos(3 * t))), 44 + i * 2);
  }
  return out;
}

async function testImport(page, state, snapshot = async () => {}) {
  const before = await state();
  const original = before.mixing.cuts[0];
  const button = '[data-mix="upload"]';
  const chosen = '.mixChoice.own [data-track][aria-pressed="true"]';
  const upload = async () => {
    const chooser = page.waitForEvent('filechooser');
    await page.click(button);
    await (await chooser).setFiles({name: '山间微风 · 试奏.wav', mimeType: 'audio/wav', buffer: music()});
    await page.waitForSelector(chosen);
  };
  await page.click('[data-track="none"]');
  await upload();
  const track = await page.locator(chosen).getAttribute('data-track');
  assert.match(track, /^bg-[a-f0-9]{24}$/);
  assert.match(await page.innerText(chosen), /山间微风/);
  assert.equal(await page.inputValue('[data-gain="music"]'), '-18');
  assert.equal(await page.isChecked('#mixAuto'), true);
  let current = await state();
  assert.equal(current.rev, before.rev);
  assert.equal(current.mixing.tracks.length, before.mixing.tracks.length + 1);
  assert.equal(current.mixing.cuts[0].key, original.key);
  assert.deepEqual(current.mixing.cuts[0].exports, original.exports);
  assert.equal(current.mixing.cuts[0].ready, true);
  await page.click('[data-mix="credit"]');
  const credit = await page.innerText('#modal');
  assert.match(credit, /自备配乐/);
  assert.doesNotMatch(credit, /CC0|CC BY|undefined/);
  await page.click('#modal [data-do="dismiss"]');
  await snapshot('import');
  await page.click('[data-track="dew"]');
  await page.click('#mixPlay');
  await page.waitForFunction(() => !document.querySelector('#mixVideo').paused);
  const ranges = [];
  const listen = response => {
    if (response.url().endsWith('/' + track + '.f32')) ranges.push(response.status());
  };
  page.on('response', listen);
  const start = await page.locator('#mixVideo').evaluate(v => v.currentTime);
  await page.click('[data-track="' + track + '"]');
  await page.waitForFunction(prev => document.querySelector('#mixVideo').currentTime >= prev + 2.4, start);
  await page.click('#mixPlay');
  page.off('response', listen);
  assert(ranges.length >= 3 && ranges.every(s => s === 206));
  await page.click('[data-mix="export"]');
  await page.waitForSelector('#mixDownload a', {timeout: 90000});
  const exported = await state();
  assert.equal(exported.current, before.current);
  const result = exported.mixing.cuts[0].exports.find(x => x.settings.track === track);
  assert(result && result.credit === '' && result.settings.duck === 6);
  const url = await page.getAttribute('#mixDownload a', 'href');
  await page.reload({waitUntil: 'domcontentloaded'});
  await page.waitForSelector(chosen);
  assert.equal(await page.locator(chosen).getAttribute('data-track'), track);
  await page.click('[data-track="none"]');
  await upload();
  assert.equal(await page.locator('.mixChoice.own').count(), 1);
  assert.equal(await page.getAttribute('#mixDownload a', 'href'), url);
  await page.click('[data-remove-music="' + track + '"]');
  await page.click('#modal [data-do="confirm"]');
  await page.waitForSelector('.mixChoice.own', {state:'detached'});
  await page.waitForSelector('#mixNone[aria-pressed="true"]');
  current = await state();
  assert.equal(current.mixing.cuts[0].exports.length, original.exports.length + 1);
  assert.equal(current.mixing.tracks.length, before.mixing.tracks.length);
  const response = await page.request.get(new URL(url, page.url()).href, {headers:{Range:'bytes=0-39'}});
  assert.equal(response.status(), 206);
  await page.click('[data-track="mist"]');
  await page.waitForSelector('#mixDownload a');
  console.log('Imported music, hot switch, looping, export, persistence, duplicate and removal passed.');
}

module.exports = {testImport, music};
