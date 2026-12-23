// Build with ./build.sh, then run node tools/prime-stamp-smoke.mjs.
import assert from 'node:assert/strict';
import { mkdtempSync, readFileSync, rmSync } from 'node:fs';
import { createServer } from 'node:http';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { launch } from './cdp.mjs';

const model = (key, prime2k, verdict = 'Choice') => ({ key, name: key, choice: { verdict, speed: { decode_tps: 10 } }, prime2k });
const passed = { status: 'done', verdict: {
  overall: 'pass', behaviour: { result: 'pass' },
  scores: ['coding', 'chat', 'school'].map(key => ({ key, result: 'pass' }))
} };
const pending = { ...passed, verdict: { ...passed.verdict, overall: 'pending' } };
const failed = { ...passed, verdict: { ...passed.verdict, overall: 'fail', behaviour: { result: 'fail' } } };
const withdrawn = { ...passed,
  sections: [{ key: 'coding', class_keys: ['realworld_coding'] }],
  classes: [{ key: 'realworld_coding', status: 'withdrawn_pending_rerun' }]
};
const feed = { schema: 'local-ai-results-2', benchmarks: {
  choice: { about: 'The same screen assigns Select and Choice.', verdicts: { Select: 'Needs supervision.', Choice: 'Can work with explicit instructions.' } },
  prime2k: { about: 'Who it is for.\nWhat it tests.' }
}, models: [
  model('passed', passed), model('choice-only'), model('queued', { status: 'queued' }),
  model('pending', pending), model('failed', failed), model('withdrawn', withdrawn), model('select', undefined, 'Select')
] };
const root = new URL('../publish/wwwroot/', import.meta.url);
const types = { '.html': 'text/html', '.css': 'text/css', '.js': 'text/javascript', '.json': 'application/json', '.wasm': 'application/wasm' };
const server = createServer((req, res) => {
  const url = new URL(req.url, root);
  if (url.pathname === '/results.json') {
    res.writeHead(200, { 'content-type': 'application/json' }).end(JSON.stringify(feed));
    return;
  }
  const file = new URL(url.pathname === '/' ? 'index.html' : '.' + url.pathname, root);
  try {
    assert.ok(file.href.startsWith(root.href));
    const body = readFileSync(file);
    const ext = file.pathname.match(/\.[^./]+$/)?.[0];
    res.writeHead(200, { 'content-type': types[ext] ?? 'application/octet-stream' }).end(body);
  } catch {
    res.writeHead(404).end();
  }
});
const profile = mkdtempSync(join(tmpdir(), 'bench-prime-stamp-'));
let page;
try {
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  page = await launch({ port: Number(process.env.CDP_PORT || 9351), profile });
  await page.goto('http://127.0.0.1:' + server.address().port + '/');
  const select = css => 'document.querySelector(' + JSON.stringify(css) + ')';
  const nodes = css => 'Array.from(document.querySelectorAll(' + JSON.stringify(css) + '))';
  const keys = nodes('#models .card-link') + '.map(e => e.hash.slice(3))';
  await page.waitFor(keys + '.length === 7', 60000);
  assert.deepEqual(await page.eval(keys), ['passed', 'choice-only', 'queued', 'pending', 'failed', 'withdrawn', 'select']);
  for (const [key, expected] of Object.entries({ passed: 'PRIME-2K', 'choice-only': 'Choice', queued: 'Choice', pending: 'Choice', failed: 'Choice', withdrawn: 'Choice', select: 'Select' })) {
    const stamps = nodes('.card-link[href$="m=' + key + '"] .mcard-head .stamp') + '.map(e => e.textContent.trim())';
    assert.deepEqual(await page.eval(stamps), [expected], 'header stamp for ' + key);
  }
  const chartRow = key => '.chart .row[href$="m=' + key + '"]';
  for (const [key, expected] of Object.entries({ passed: 'PRIME-2K', 'choice-only': 'Choice', withdrawn: 'Choice', select: 'Select' })) {
    assert.equal(await page.eval(select(chartRow(key) + ' .rg .mud-chip') + '?.textContent.trim()'), expected, 'hero chart grade for ' + key);
    assert.match(await page.eval(select(chartRow(key)) + '?.getAttribute("aria-label")'), new RegExp('graded ' + expected));
  }
  assert.match(await page.eval(select('.chart-foot') + '.textContent'), /PRIME-2K/);
  assert.match(await page.eval(select('.gcard-prime') + '.textContent'), /1 passed/i);
  for (const [grade, expected] of Object.entries({
    select: ['Missed a bar', 'Select', 'Needs supervision.', 'divider', 'The same screen assigns Select and Choice.', 'See the 1 model in Select'],
    choice: ['Cleared every bar', 'Choice', 'Can work with explicit instructions.', 'divider', 'The same screen assigns Select and Choice.', 'See the 5 models in Choice'],
    prime: ['1 passed', 'PRIME-2K', 'Who it is for.', 'divider', 'What it tests.', 'See the 1 model in PRIME-2K']
  })) {
    const card = '.gcard-' + grade;
    const ordered = nodes(card + ' p, ' + card + ' h3, ' + card + ' hr, ' + card + ' a') +
      '.map(e => e.tagName === "HR" ? "divider" : e.textContent.trim())';
    assert.deepEqual(await page.eval(ordered), expected, grade + ' orders verdict, divider, test and clickable count');
    assert.match(await page.eval(select(card + ' a') + '.hash'), /^#models$/);
  }
  await page.click('.gcard-prime a');
  await page.waitFor(keys + '.length === 1');
  assert.deepEqual(await page.eval(keys), ['passed']);
  await page.click('.gcard-choice a');
  await page.waitFor(keys + '.length === 5');
  assert.deepEqual(await page.eval(keys), ['choice-only', 'queued', 'pending', 'failed', 'withdrawn']);
  await page.click('.gcard-select a');
  await page.waitFor(keys + '.length === 1');
  assert.deepEqual(await page.eval(keys), ['select']);
  console.log('PASS PRIME-2K stamp, hero chart, guide counts, exclusive grade filters, and listed order');
} finally {
  await page?.close();
  server.close();
  rmSync(profile, { recursive: true, force: true });
}
