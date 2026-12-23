// Run against a locally served build with the IQ3 results.json fixture.
// Usage: node tools/memory-smoke.mjs URL [--legacy|--boundaries]; EVIDENCE optionally saves screenshots.
import assert from 'node:assert/strict';
import { mkdtempSync, mkdirSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { launch } from './cdp.mjs';

const [url, mode] = process.argv.slice(2);
assert.ok(url, 'Pass the URL of the app with a local fixture');
const profile = mkdtempSync(join(tmpdir(), 'bench-memory-'));
const page = await launch({ port: Number(process.env.CDP_PORT || 9348), profile });
const evidence = process.env.EVIDENCE;
const card = key => 'a.card-link[href$="m=' + key + '"]';
const select = css => 'document.querySelector(' + JSON.stringify(css) + ')';
const nodes = css => 'Array.from(document.querySelectorAll(' + JSON.stringify(css) + '))';
const rows = key => page.eval(nodes(card(key) + ' .vram-row') + '.map(e => Array.from(e.children, child => child.textContent.trim()).join(" "))');
const iq3Card = card('qwen4gsq');

try {
  await page.goto(url);
  await page.waitFor('!!' + select(iq3Card), 60000);
  const iq3 = await rows('qwen4gsq');
  const older = await rows('flint11');
  if (mode === '--legacy') {
    assert.deepEqual(iq3, ['Min VRAM (128k, 1x) 58.1 GB']);
    assert.deepEqual(older, ['Min VRAM (128k, 1x) 29.2 GB']);
  } else if (mode === '--boundaries') {
    assert.equal(iq3[2], 'System RAM 0 GB'); // exactly 3 GB
    assert.equal((await rows('qwen'))[2], 'System RAM 0 GB'); // under 3 GB
    assert.equal((await rows('stock'))[2], 'System RAM 3.1 GB'); // just over 3 GB
    assert.equal((await rows('stockqwen')).length, 1); // incomplete split
  } else {
    assert.deepEqual(iq3, ['Total memory (128K, 1 lane) 58.1 GB', 'GPU memory 16.9 GB', 'System RAM 41.2 GB']);
    assert.deepEqual(older, ['Total memory (128K, 1 lane) 29.2 GB']);
    const note = await page.eval(select('footer') + '.textContent');
    for (const claim of ['128 GB unified memory', 'Strix Halo', 'engine', '3 GB or less', 'PCIe speed was not tested']) assert.ok(note.includes(claim), claim);
    for (const width of [375, 768, 1440]) {
      await page.size(width, 900);
      assert.ok(await page.eval(nodes(iq3Card + ' .vram-row') + '.every(row => row.scrollWidth <= row.clientWidth)'), 'memory rows fit at ' + width + 'px');
    }
    if (evidence) {
      mkdirSync(evidence, { recursive: true });
      await page.eval(select(iq3Card) + '.scrollIntoView({block: "center"})');
      for (const theme of ['light', 'dark']) {
        await page.os(theme === 'dark');
        await page.waitFor('document.documentElement.dataset.theme === ' + JSON.stringify(theme));
        await page.shot(join(evidence, 'memory-' + theme + '.png'));
      }
    }
    await page.mouse(iq3Card);
    await page.waitFor(nodes('tr') + '.some(r => r.textContent.includes("GPU memory"))');
    const detail = await page.eval(nodes('tr') + '.map(r => r.textContent)');
    assert.ok(detail.some(r => /GPU memory\s*16\.9 GB/.test(r)));
    assert.ok(detail.some(r => /System RAM\s*41\.2 GB/.test(r)));
  }
  console.log('PASS memory smoke ' + (mode ?? '(IQ3, older data, footer, responsive rows and detail)'));
} finally {
  await page.close();
}
