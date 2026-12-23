// Drives the built site in headless Chrome and checks that it renders the data and behaves like the source page.
import { launch, sleep } from './cdp.mjs';
import { mkdirSync, readFileSync, writeFileSync, statSync } from 'node:fs';
import { createServer } from 'node:http';
import { extname, normalize, join } from 'node:path';

const here = new URL('..', import.meta.url).pathname;
// Fix round 2: verify.mjs used to need site/ already served at 127.0.0.1:8471; without that server it only
// timed out waiting for '.rows .row'. With no URL argument it now serves site/ itself on 127.0.0.1:8471 (static, read-only, no
// cache) and stops the server at the end. With a URL argument it checks first that the URL answers, and says so plainly if not.
const TYPES = { '.html': 'text/html; charset=utf-8', '.js': 'text/javascript', '.mjs': 'text/javascript', '.css': 'text/css', '.json': 'application/json',
  '.wasm': 'application/wasm', '.png': 'image/png', '.jpg': 'image/jpeg', '.mp4': 'video/mp4', '.svg': 'image/svg+xml', '.ico': 'image/x-icon',
  '.woff2': 'font/woff2', '.dat': 'application/octet-stream', '.pdb': 'application/octet-stream', '.br': 'application/octet-stream', '.gz': 'application/gzip' };
let server = null;
const slow = {};  // test-only: path -> ms to wait before answering (a deliberately late script)
async function serveSite(port) {
  const root = normalize(here + 'site/');
  server = createServer((q, r) => {
    let p = decodeURIComponent(new URL(q.url, 'http://x').pathname); if (p.endsWith('/')) p += 'index.html';
    const f = normalize(join(root, p));
    let ok = f.startsWith(root); try { ok = ok && statSync(f).isFile(); } catch { ok = false; }
    if (!ok) { r.writeHead(404); r.end('not found'); return; }
    r.writeHead(200, { 'content-type': TYPES[extname(f)] || 'application/octet-stream', 'cache-control': 'no-store' });
    const body = readFileSync(f), wait = slow[p] || 0;
    if (wait) setTimeout(() => r.end(body), wait); else r.end(body);
  });
  await new Promise((res, rej) => { server.once('error', rej); server.listen(port, '127.0.0.1', res); });
}
const sitePort = Number(process.env.SITE_PORT || 8471);
const base = process.argv[2] || `http://127.0.0.1:${sitePort}/index.html`;
if (!process.argv[2]) {
  try { await serveSite(sitePort); console.log('serving ' + here + 'site/ at ' + base); }
  catch (e) { console.log(`FAIL site server  [port ${sitePort} busy or unusable: ${e.code || e.message}; stop the other server or pass a URL]`); process.exit(1); }
} else {
  try { const r = await fetch(base, { cache: 'no-store' }); if (!r.ok) throw new Error('http ' + r.status); }
  catch (e) { console.log(`FAIL site reachable  [${base}: ${e.message}; serve site/ there or run without a URL]`); process.exit(1); }
}
// Round 3: SHOTS=<dir> puts the screenshots elsewhere (W/shots3); CDP_PORT picks the Chrome port; NOSNAP_BASE is a test-only site built
// without the saved copy and without results.json (tools/build-nosnap.sh), for the error screen.
const out = (process.env.SHOTS ? process.env.SHOTS.replace(/\/?$/, '/') : here + 'shots/');
const nosnapBase = process.env.NOSNAP_BASE || '';
mkdirSync(out, { recursive: true });
const data = JSON.parse(readFileSync(here + 'site/results.json', 'utf8'));
const results = [];
const check = (name, pass, detail = '') => { results.push({ name, pass: !!pass, detail: String(detail) }); console.log((pass ? 'PASS ' : 'FAIL ') + name + (detail ? '  [' + detail + ']' : '')); };
const text = sel => `(document.querySelector(${JSON.stringify(sel)})?.textContent || '').replace(/\\s+/g, ' ').trim()`;
const count = sel => `document.querySelectorAll(${JSON.stringify(sel)}).length`;
const ready = `document.querySelectorAll('.rows .row').length > 0`;

const page = await launch({ port: Number(process.env.CDP_PORT || 9333), profile: here + '.chrome-profile' + (process.env.CDP_PORT ? '-' + process.env.CDP_PORT : '') });
// Round 3: builds added after the 2026-12-11 snapshot (Loom) can have no Choice result yet; the chart lists only models with a value.
const tps = m => m.choice?.speed?.decode_tps;
const charted = data.models.filter(m => Number.isFinite(tps(m)));
const N = data.models.length;
const cnt3 = (doc, g) => doc.models.filter(m => g === 'prime' ? !!m.prime2k : (m.choice?.verdict_label || '').startsWith(g === 'choice' ? 'Choice' : 'Select')).length;
const savedCopy = JSON.parse(readFileSync(here + 'src/Data/snapshot.json', 'utf8'));  // the copy saved inside the app (15 models)
const splitLabel = k => `(document.querySelector('.split-${k} .mud-split-button-primary')?.textContent || '').trim()`;
async function pickSplit(k, item) {
  await page.mouse(`.split-${k} .mud-menu-icon-button-activator`);
  await page.waitFor(`!!document.querySelector('.mud-popover-open .${k}-item-${item}')`, 5000);
  await page.eval(`document.querySelector('.mud-popover-open .${k}-item-${item}').click()`);
  await sleep(500);
}
try {
  /* ---- desktop ---- */
  await page.size(1440, 900);
  await page.goto(base);
  await page.waitFor(ready, 60000);
  await sleep(2300);
  check('title', (await page.eval('document.title')) === 'Local AI results: one Strix Halo box');
  check('hero names the chip', (await page.eval(text('h1'))) === 'AMD Ryzen AI Max+ 395', await page.eval(text('h1')));
  check('status line shows the data time and the last check', /Results from .+\. Checked .+; re-reads every minute\./.test(await page.eval(text('.sync'))), await page.eval(text('.sync')));
  check('chart has one row per model with a speed', (await page.eval(count('.rows .row'))) === charted.length, await page.eval(count('.rows .row')));
  const fastest = [...charted].sort((a, b) => tps(b) - tps(a))[0];
  check('chart is sorted fastest first', (await page.eval(text('.rows li:first-child .rn'))) === fastest.name, await page.eval(text('.rows li:first-child .rn')));
  check('one card per model', (await page.eval(count('.mcard'))) === data.models.length, await page.eval(count('.mcard')));
  check('heading counts the models', (await page.eval(text('#models h2'))) === `All ${N} models`, await page.eval(text('#models h2')));
  check('hardware plate shown once', (await page.eval(count('.plate'))) === 1);
  check('plate lists the GPU', (await page.eval(text('.plate'))).includes(data.hardware.gpu));
  const tally = await page.eval(text('.tally:nth-of-type(1)')) + ' | ' + await page.eval(`Array.from(document.querySelectorAll('.tally')).map(e => e.textContent.replace(/\\s+/g,' ').trim()).join(' | ')`);
  check('tally counts Choice, Select and PRIME-2K (from the data)', new RegExp(`Choice ?${cnt3(data, 'choice')}\\b`).test(tally) && new RegExp(`Select ?${cnt3(data, 'select')}\\b`).test(tally) && new RegExp(`PRIME-2K ?${cnt3(data, 'prime')} queued`).test(tally), tally);
  check('grades section explains three bars', (await page.eval(count('.bar-item'))) === 3);
  // Owner decision (2026-12-11): the judges are not named.
  check('PRIME-2K grade card: "Judged by two independent frontier models where answers need a judge."', (await page.eval(`document.body.innerText`)).includes('Judged by two independent frontier models where answers need a judge.'));
  check('no judge is named (no Grok or ChatGPT on the page or in results.json)', !/Grok|ChatGPT/.test(await page.eval(`document.body.innerText`)) && !/Grok|ChatGPT/.test(JSON.stringify(data)) && !/Grok|ChatGPT/.test(readFileSync(here + 'src/Data/snapshot.json', 'utf8')));
  check('three grade cards', (await page.eval(count('.gcard'))) === 3);
  check('thumbnails loaded', await page.eval(`Array.from(document.querySelectorAll('.th img')).length > 20 && Array.from(document.querySelectorAll('.th img')).slice(0, 6).every(i => i.complete && i.naturalWidth > 0)`));
  const wording = await page.eval(`document.body.innerText`);
  check('no "eligible" or "qualified" wording', !/eligib|qualif/i.test(wording));
  await page.shot(out + 'desktop.png');

  // chart metric toggle
  await page.eval(`Array.from(document.querySelectorAll('.seg button')).find(b => b.textContent.trim() === 'Questions').click()`);
  await sleep(400);
  const qd = data.models.filter(m => Number.isFinite(m.choice?.questions_pct));
  const best = [...qd].sort((a, b) => b.choice.questions_pct - a.choice.questions_pct)[0];
  check('Questions metric: dots, whiskers and the 95% line', (await page.eval(count('.rows .dot'))) === qd.length && (await page.eval(count('.rows .ci'))) === qd.length && (await page.eval(count('.rows .thr'))) === qd.length);
  check('Questions metric sorts best first', (await page.eval(text('.rows li:first-child .rn'))) === best.name, await page.eval(text('.rows li:first-child .rn')));
  check('Questions metric note', (await page.eval(text('.chart-foot'))).includes('Dashed line: the 95% bar.'), await page.eval(text('.chart-foot')));
  await page.shot(out + 'desktop-questions.png');
  await page.eval(`Array.from(document.querySelectorAll('.seg button')).find(b => b.textContent.trim() === 'First token').click()`);
  await sleep(400);
  const quickest = data.models.filter(m => Number.isFinite(m.choice?.speed?.ttft_s)).sort((a, b) => a.choice.speed.ttft_s - b.choice.speed.ttft_s)[0];
  check('First token metric sorts shortest first', (await page.eval(text('.rows li:first-child .rn'))) === quickest.name, await page.eval(text('.rows li:first-child .rn')));

  // filter, search, sort
  await pickSplit('grade', 'select');  // round 3: the grade split button replaced the chip set
  check('Select filter shows 5 cards', (await page.eval(count('.mcard'))) === 5, await page.eval(text('.count')));
  check('count line', (await page.eval(text('.count'))) === `Showing 5 of ${N}.`, await page.eval(text('.count')));
  await pickSplit('grade', 'all');
  await page.eval(`(() => { const i = document.querySelector('.tools input'); i.focus(); i.value = 'crucible'; i.dispatchEvent(new Event('input', { bubbles: true })); })()`);
  await sleep(500);
  check('search "crucible" finds 2', (await page.eval(count('.mcard'))) === 2, await page.eval(count('.mcard')));
  await page.eval(`(() => { const i = document.querySelector('.tools input'); i.value = 'zzzz'; i.dispatchEvent(new Event('input', { bubbles: true })); })()`);
  await sleep(500);
  check('empty state', (await page.eval(text('.empty'))).startsWith('No model matches “zzzz”.'), await page.eval(text('.empty')));
  await page.eval(`document.querySelector('.empty button').click()`);
  await sleep(500);
  check('"Show all models" resets', (await page.eval(count('.mcard'))) === N && (await page.eval(`document.querySelector('.tools input').value`)) === '');
  check('sort starts "As listed"', (await page.eval(`document.querySelector('.tools .mud-select input').value`)) === 'As listed', await page.eval(`document.querySelector('.tools .mud-select input').value`));
  await page.mouse('.tools .mud-select .mud-input-control');
  await sleep(600);
  const opts = await page.eval(`Array.from(document.querySelectorAll('.mud-popover-open .mud-list-item')).map(e => e.textContent.trim()).join(' | ')`);
  check('sort offers five orders (round 3: VRAM required)', opts === 'As listed | Fastest first | Best questions score | Name, A to Z | VRAM required', opts);
  await page.eval(`Array.from(document.querySelectorAll('.mud-popover-open .mud-list-item')).find(e => e.textContent.trim() === 'Fastest first')?.click()`);
  await sleep(600);
  check('sort fastest first', (await page.eval(text('.mcard h3'))) === fastest.name, await page.eval(text('.mcard h3')));
  check('sort shows its label', (await page.eval(`document.querySelector('.tools .mud-select input').value`)) === 'Fastest first', await page.eval(`document.querySelector('.tools .mud-select input').value`));
  await page.mouse('.tools .mud-select .mud-input-control');
  await sleep(600);
  await page.eval(`Array.from(document.querySelectorAll('.mud-popover-open .mud-list-item')).find(e => e.textContent.trim() === 'Name, A to Z')?.click()`);
  await sleep(600);
  const byName = await page.eval(`Array.from(document.querySelectorAll('.mcard h3')).map(e => e.textContent.trim()).join(' | ')`);
  const wantNames = data.models.map(m => m.name).sort((a, b) => a.localeCompare(b, 'en', { numeric: true })).join(' | ');
  check('sort by name matches the browser\'s own name order', byName === wantNames, byName);
  await page.mouse('.tools .mud-select .mud-input-control');
  await sleep(600);
  await page.eval(`Array.from(document.querySelectorAll('.mud-popover-open .mud-list-item')).find(e => e.textContent.trim() === 'Fastest first')?.click()`);
  await sleep(600);

  // tally link filters and jumps
  await page.eval(`window.scrollTo(0, 0)`);
  await page.eval(`Array.from(document.querySelectorAll('.tally')).find(e => e.textContent.includes('PRIME')).click()`);
  await sleep(600);
  check('PRIME-2K tally filters to 2 and jumps to the list', (await page.eval(count('.mcard'))) === 2 && (await page.eval('window.scrollY')) > 500 && (await page.eval('location.hash')) === '#models', (await page.eval('window.scrollY')) + ' ' + (await page.eval('location.hash')));
  await page.shot(out + 'desktop-models.png');

  // open a model from its card
  const h0 = await page.eval('history.length');
  await page.eval(`document.querySelector('.card-link').click()`);
  await page.waitFor(count('.model-dlg') + ' > 0', 5000);
  await sleep(700);
  const opened = await page.eval(text('#d-name'));
  check('card opens the model dialog', opened.length > 0 && /^#m=/.test(await page.eval('location.hash')), opened + ' ' + (await page.eval('location.hash')));
  check('opening pushes one history entry', (await page.eval('history.length')) === h0 + 1, h0 + ' -> ' + (await page.eval('history.length')));
  check('dialog position', (await page.eval(text('.dlg-bar p'))) === 'Model 1 of 2', await page.eval(text('.dlg-bar p')));
  check('dialog shows three bar tiles', (await page.eval(count('.model-dlg .check'))) === 3);
  check('dialog shows five section scores', (await page.eval(count('.model-dlg .sbars li'))) === 5);
  check('dialog shows PRIME-2K status', (await page.eval(text('.prime-box'))).includes('Queued') && (await page.eval(text('.prime-box'))).includes('0 of 2,050 cases run'), await page.eval(text('.prime-box')));
  check('dialog shows the build', (await page.eval(text('.model-dlg .sec:last-of-type'))).includes('Quantization'));
  await page.shot(out + 'desktop-dialog.png');
  await page.key('ArrowRight');
  await sleep(600);
  const second = await page.eval(text('#d-name'));
  check('ArrowRight steps to the next model without a new history entry', second !== opened && (await page.eval(text('.dlg-bar p'))) === 'Model 2 of 2' && (await page.eval('history.length')) === h0 + 1, second + ' / ' + (await page.eval(text('.dlg-bar p'))));
  check('Next is disabled on the last model', await page.eval(`Array.from(document.querySelectorAll('.dlg-bar button')).find(b => b.textContent.includes('Next')).disabled`));
  await page.eval(`Array.from(document.querySelectorAll('.dlg-bar button')).find(b => b.textContent.includes('Prev')).click()`);
  await sleep(600);
  check('Prev steps back', (await page.eval(text('#d-name'))) === opened, await page.eval(text('#d-name')));

  // screenshot viewer
  await page.eval(`document.querySelector('.model-dlg .shot').click()`);
  await page.waitFor(count('.viewer') + ' > 0', 5000);
  await page.waitFor(`(() => { const i = document.querySelector('.viewer img'); return i && i.complete && i.naturalWidth > 0 && !i.classList.contains('d-none'); })()`, 15000);
  check('viewer shows the full screenshot', true, await page.eval(text('.vw-cap')));
  check('viewer caption', /^Landing page, desktop 1 of 4 · /.test(await page.eval(text('.vw-cap'))), await page.eval(text('.vw-cap')));
  await page.shot(out + 'desktop-viewer.png');
  await page.key('ArrowRight');
  await sleep(700);
  check('ArrowRight steps the screenshot, not the model', /^Landing page, phone 2 of 4/.test(await page.eval(text('.vw-cap'))) && (await page.eval(text('#d-name'))) === opened, await page.eval(text('.vw-cap')));
  await page.key('Escape');
  await sleep(600);
  check('Escape closes the viewer only', (await page.eval(count('.viewer'))) === 0 && (await page.eval(count('.model-dlg'))) === 1);
  await page.key('Escape');
  await sleep(800);
  check('Escape closes the model and clears the address', (await page.eval(count('.model-dlg'))) === 0 && !/^#m=/.test(await page.eval('location.hash')), await page.eval('location.hash'));
  check('closing went back, so the list filter jump is still the current entry', (await page.eval('location.hash')) === '#models', await page.eval('location.hash'));

  // open from the chart, close with the button, then browser back/forward
  await page.eval(`window.scrollTo(0, 0)`);
  await page.eval(`document.querySelector('.rows .row').click()`);
  await page.waitFor(count('.model-dlg') + ' > 0', 5000);
  await sleep(500);
  const fromChart = await page.eval(text('#d-name'));
  check('chart row opens its model', fromChart === quickest.name, fromChart);
  await page.eval(`Array.from(document.querySelectorAll('.dlg-bar button')).find(b => b.textContent.trim() === 'Close').click()`);
  await sleep(800);
  check('Close button closes', (await page.eval(count('.model-dlg'))) === 0 && !/^#m=/.test(await page.eval('location.hash')));
  await page.eval('history.forward()');
  await sleep(900);
  check('browser forward reopens the model', (await page.eval(count('.model-dlg'))) === 1 && (await page.eval(text('#d-name'))) === fromChart, await page.eval('location.hash'));
  await page.eval('history.back()');
  await sleep(900);
  check('browser back closes it', (await page.eval(count('.model-dlg'))) === 0);

  /* ---- deep link, a model with missing pieces ---- */
  await page.goto('about:blank');
  await sleep(300);
  await page.goto(base + '#m=twa');
  await page.waitFor(count('.model-dlg') + ' > 0', 60000);
  await sleep(1200);
  check('deep link #m=twa opens that model', (await page.eval(text('#d-name'))) === 'Flint-Uncut-TWA', await page.eval(text('#d-name')));
  check('missed bars are marked', (await page.eval(count('.model-dlg .check.miss'))) === 2, await page.eval(count('.model-dlg .check.miss')));
  const twaShow = await page.eval(`Array.from(document.querySelectorAll('.model-dlg .sec')).filter(e => /Showcase/.test(e.querySelector('h3')?.textContent || '')).map(e => e.textContent).join(' ')`);
  check('a missing piece says "No output.", never pending/awaiting review or held', /No output\./.test(twaShow) && !/review|held/i.test(twaShow), twaShow.slice(0, 160));
  check('missing showcase pieces say so', (await page.eval(count('.model-dlg .none-box'))) === 2 && (await page.eval(text('.model-dlg .none-box'))).includes('No output. Flint-Uncut-TWA produced nothing for this piece.'), await page.eval(text('.model-dlg .none-box')));
  check('Select model: PRIME-2K note', (await page.eval(text('.model-dlg'))).includes('PRIME-2K runs on models that pass Choice.'));
  const twaV = data.models.find(m => m.key === 'twa').choice.verdict;
  check('C4: the dialog shows the complete literal verdict', (await page.eval(`document.querySelector('.model-dlg .verdict-full .verdict-text')?.textContent ?? ''`)) === twaV, twaV);
  await page.shot(out + 'desktop-dialog-select.png');
  await page.key('Escape');
  await sleep(800);
  check('closing a deep link leaves the page without the #m= address', (await page.eval(count('.model-dlg'))) === 0 && !(await page.eval('location.hash')).startsWith('#m='), await page.eval('location.href'));

  /* ---- a model with a clip ---- */
  await page.goto('about:blank');
  await sleep(300);
  await page.goto(base + '#m=qwen');
  await page.waitFor(count('.model-dlg') + ' > 0', 60000);
  await sleep(1000);
  const showText = await page.eval(`Array.from(document.querySelectorAll('.model-dlg .sec')).filter(e => /Showcase/.test(e.querySelector('h3')?.textContent || '')).map(e => e.textContent).join(' ')`);
  check('showcase block never says review/held (no-filter rule)', showText.length > 0 && !/review|held/i.test(showText), showText.slice(0, 120));
  check('dashboard clip is offered with its poster', await page.eval(`(() => { const v = document.querySelector('.model-dlg video'); return !!v && v.getAttribute('src') === 'showcase/qwen/dashboard-clip.mp4' && v.getAttribute('poster') === 'showcase/qwen/dashboard-poster.jpg' && v.controls; })()`));

  /* ---- tablet and phone ---- */
  await page.size(820, 1180, true);
  await page.goto('about:blank');
  await sleep(300);
  await page.goto(base);
  await page.waitFor(ready, 60000);
  await sleep(2300);
  check('tablet: no sideways scroll', await page.eval('document.documentElement.scrollWidth <= window.innerWidth + 1'), await page.eval('document.documentElement.scrollWidth + " / " + window.innerWidth'));
  await page.shot(out + 'tablet.png');

  await page.size(390, 844, true);
  await page.goto('about:blank');
  await sleep(300);
  await page.goto(base);
  await page.waitFor(ready, 60000);
  await sleep(2300);
  check('phone: no sideways scroll', await page.eval('document.documentElement.scrollWidth <= window.innerWidth + 1'), await page.eval('document.documentElement.scrollWidth + " / " + window.innerWidth'));
  check('phone: plate comes after the chart', await page.eval(`document.querySelector('.plate').getBoundingClientRect().top > document.querySelector('.chart').getBoundingClientRect().bottom`));
  check('phone: plate shown once', (await page.eval(count('.plate'))) === 1);
  await page.shot(out + 'phone.png');
  await page.shot(out + 'phone-full.png', true);
  await page.eval(`document.querySelector('.card-link').click()`);
  await page.waitFor(count('.model-dlg') + ' > 0', 5000);
  await sleep(900);
  check('phone: the model dialog fills the screen', await page.eval(`(() => { const r = document.querySelector('.model-dlg').getBoundingClientRect(); return r.width >= window.innerWidth - 1 && r.height >= window.innerHeight - 1; })()`));
  await page.shot(out + 'phone-dialog.png');

  /* ---- dark system theme ---- */
  await page.send('Emulation.setEmulatedMedia', { features: [{ name: 'prefers-color-scheme', value: 'dark' }] });
  await page.size(1440, 900);
  await page.goto('about:blank');
  await sleep(300);
  await page.goto(base);
  await page.waitFor(ready, 60000);
  await sleep(2300);
  check('dark system theme: dark page, light ink', (await page.eval(`getComputedStyle(document.body).backgroundColor`)) === 'rgb(20, 19, 24)' && (await page.eval(`getComputedStyle(document.querySelector('h1')).color`)) === 'rgb(238, 236, 243)', await page.eval(`getComputedStyle(document.body).backgroundColor + ' / ' + getComputedStyle(document.querySelector('h1')).color`));
  await page.shot(out + 'desktop-dark.png');
  await page.send('Emulation.setEmulatedMedia', { features: [{ name: 'prefers-color-scheme', value: 'light' }] });

  /* ---- results.json unreachable, then back and changed: the page updates in place within a minute ---- */
  const file = here + 'site/results.json';
  const original = readFileSync(file);
  try {
    await page.send('Network.setBlockedURLs', { urls: ['*results.json*'] });
    await page.goto('about:blank');
    await sleep(300);
    await page.goto(base);
    await page.waitFor(ready, 60000);
    await sleep(800);
    const offline = await page.eval(text('.sync'));
    check('unreachable results.json: the saved copy is shown, with a warning', offline.includes("results.json can't be read from here, so this is the copy saved inside the page. Trying again every minute.") && (await page.eval(count('.sync.warn'))) === 1 && (await page.eval(count('.mcard'))) === savedCopy.models.length, offline);
    await page.shot(out + 'desktop-offline.png');
    const edited = JSON.parse(original.toString('utf8'));
    edited.models[0].name = 'Renamed While Open';
    writeFileSync(file, JSON.stringify(edited));
    await page.send('Network.setBlockedURLs', { urls: [] });
    await page.eval(`window.__mark = 1`);
    await page.waitFor(`document.querySelector('.sync') && !document.querySelector('.sync').classList.contains('warn')`, 75000);
    await sleep(500);
    check('next minute: results.json is read again and the page updates in place', (await page.eval('window.__mark')) === 1 && (await page.eval(`Array.from(document.querySelectorAll('.mcard h3')).some(e => e.textContent.trim() === 'Renamed While Open')`)) && /Checked .+; re-reads every minute\./.test(await page.eval(text('.sync'))), await page.eval(text('.sync')));
  } finally {
    writeFileSync(file, original);
  }

  /* ---- every image path in results.json is served (200) ---- */
  const paths = [...new Set(data.models.flatMap(m => (m.showcase || []).flatMap(p => Object.values(p.images || {}))))];
  const statuses = await page.eval(`Promise.all(${JSON.stringify(paths)}.map(u => fetch(new URL(u, location.href), { method: 'HEAD', cache: 'no-store' }).then(r => r.status, () => 0)))`);
  const bad = paths.filter((u, i) => statuses[i] !== 200);
  check('every images path in results.json returns 200', paths.length > 0 && bad.length === 0, paths.length + ' paths' + (bad.length ? '; bad: ' + bad.slice(0, 3).join(' ') : ''));

  /* ---- content warning (fixture results.json; the live data is restored after) ---- */
  const before = readFileSync(file);
  try {
    const fx = JSON.parse(before.toString('utf8'));
    const wm = fx.models.find(m => m.key === 'qwen');
    const wp = wm.showcase.find(p => p.piece === 'landing');
    wp.warning = 'Fixture warning text';
    const FV = 'Choice (fixture verdict)\nsecond line  with  spaces <b>not bold</b> & more';
    wm.choice.verdict = FV;  // C4: a multi-line verdict with markup characters, shown exactly as written
    writeFileSync(file, JSON.stringify(fx));
    await page.send('Network.setCacheDisabled', { cacheDisabled: true });
    await page.size(1440, 900);
    await page.goto('about:blank');
    await sleep(300);
    await page.goto(base);
    await page.waitFor(ready, 60000);
    await sleep(2300);
    check('warning: the warned piece still lists on its card, as a "Content warning" tile', (await page.eval(count('.th-warn'))) === 1 && (await page.eval(text('.th-warn'))).includes('Content warning') && (await page.eval(text('.th-warn'))).includes('Landing page'), await page.eval(text('.th-warn')));
    check('warning: the tile shows no image of the piece', await page.eval(`!document.querySelector('.th-warn img') && !Array.from(document.querySelectorAll('.mcard img')).some(i => (i.getAttribute('src') || '').includes('showcase/qwen/landing'))`));
    await page.goto('about:blank');
    await sleep(300);
    await page.goto(base + '#m=qwen');
    await page.waitFor(count('.model-dlg') + ' > 0', 60000);
    await sleep(1200);
    check('C4: a multi-line verdict shows exactly as written (escaped, line break kept)', (await page.eval(`document.querySelector('.model-dlg .verdict-full .verdict-text')?.textContent ?? ''`)) === FV
      && (await page.eval(`document.querySelectorAll('.model-dlg .verdict-full b').length`)) === 0
      && (await page.eval(`getComputedStyle(document.querySelector('.model-dlg .verdict-full .verdict-text')).whiteSpace`)) === 'pre-wrap',
      await page.eval(`document.querySelector('.model-dlg .verdict-full')?.innerHTML ?? 'none'`));
    check('warning: the dialog shows the warning text', (await page.eval(text('.model-dlg .warn-box'))).includes('Content warning: Fixture warning text'), await page.eval(text('.model-dlg .warn-box')));
    check('warning: shots of the warned piece are not rendered before the click', (await page.eval(count('.model-dlg .shot'))) === 2 && await page.eval(`!Array.from(document.querySelectorAll('.model-dlg img')).some(i => (i.getAttribute('src') || '').includes('showcase/qwen/landing'))`), await page.eval(count('.model-dlg .shot')));
    check('warning: "Show anyway" is a keyboard-reachable button', await page.eval(`(() => { const b = document.querySelector('.model-dlg .warn-show'); return !!b && b.tagName === 'BUTTON' && b.tabIndex >= 0 && /Show anyway/.test(b.textContent); })()`));
    await page.eval(`document.querySelector('.model-dlg .shot').click()`);
    await page.waitFor(count('.viewer') + ' > 0', 5000);
    await sleep(600);
    const cap1 = await page.eval(text('.vw-cap'));
    await page.key('ArrowRight'); await sleep(500);
    const cap2 = await page.eval(text('.vw-cap'));
    await page.key('ArrowRight'); await sleep(500);
    const cap3 = await page.eval(text('.vw-cap'));
    check('warning: the viewer does not step into the unrevealed piece', /^Live dashboard, desktop 1 of 2/.test(cap1) && /^Live dashboard, phone 2 of 2/.test(cap2) && /^Live dashboard, desktop 1 of 2/.test(cap3), [cap1, cap2, cap3].join(' / '));
    await page.key('Escape'); await sleep(600);
    await page.eval(`document.querySelector('.model-dlg .warn-show').click()`);
    await sleep(800);
    check('warning: after "Show anyway" the shots render', (await page.eval(count('.model-dlg .shot'))) === 4 && (await page.eval(count('.model-dlg .warn-box'))) === 0 && (await page.eval(text('.model-dlg'))).includes('Content warning: Fixture warning text'), await page.eval(count('.model-dlg .shot')));
    await page.eval(`document.querySelector('.model-dlg .shot').click()`);
    await page.waitFor(count('.viewer') + ' > 0', 5000);
    await sleep(600);
    check('warning: after the click the viewer steps through the revealed piece', /^Landing page, desktop 1 of 4/.test(await page.eval(text('.vw-cap'))), await page.eval(text('.vw-cap')));
    await page.shot(out + 'desktop-warning.png');
    await page.key('Escape'); await sleep(500);
  } finally {
    writeFileSync(file, before);
    await page.send('Network.setCacheDisabled', { cacheDisabled: false });
  }

  /* ---- Round 3 (W/DESIGN-R3.md D2-D5): Min VRAM row, VRAM order, the two split buttons, dialog Build row ---- */
  {
    await page.size(1440, 900);
    await page.goto('about:blank'); await sleep(300);
    await page.goto(base); await page.waitFor(ready, 60000); await sleep(2300);
    const rows = await page.eval(`Array.from(document.querySelectorAll('.mcard')).map(c => { const r = c.querySelector('.vram-row'); return r ? r.querySelector('.vram-l').textContent.trim() + '=' + r.querySelector('.vram-v').textContent.trim() : 'none'; })`);
    const measuredLive = data.models.filter(m => m.memory && Number.isFinite(m.memory.min_gb_128k)).length;
    check('R3 D2: every card has the Min VRAM row above its stats', rows.length === N && rows.every(r => r.startsWith('Min VRAM (128k, 1x)=')) &&
      await page.eval(`Array.from(document.querySelectorAll('.mcard')).every(c => { const r = c.querySelector('.vram-row'), s = c.querySelector('.stats'), d = r?.nextElementSibling; return r && s && d?.classList.contains('vram-rule') && r.getBoundingClientRect().bottom <= s.getBoundingClientRect().top + 1; })`), rows.slice(0, 2).join(' | '));
    check('R3 D2: unmeasured builds say "not measured" in the secondary colour', measuredLive > 0 || (rows.every(r => r.endsWith('=not measured')) &&
      await page.eval(`getComputedStyle(document.querySelector('.vram-none')).color === getComputedStyle(document.querySelector('.mcard .mud-text-secondary')).color`)), rows[0]);
    // the grade split button
    check('R3 D4: grade split button label and toggle name', (await page.eval(splitLabel('grade'))) === `Grade: All (${N})` && await page.eval(`!!document.querySelector('.split-grade button[aria-label="Choose grade"][aria-haspopup="menu"]')`), await page.eval(splitLabel('grade')));
    check('R3 D4: VRAM split button label and toggle name', (await page.eval(splitLabel('vram'))) === 'VRAM: any' && await page.eval(`!!document.querySelector('.split-vram button[aria-label="Choose VRAM"][aria-haspopup="menu"]')`), await page.eval(splitLabel('vram')));
    check('R3 D4: the two split buttons sit side by side', await page.eval(`(() => { const a = document.querySelector('.split-grade').getBoundingClientRect(), b = document.querySelector('.split-vram').getBoundingClientRect(); return Math.abs(a.top - b.top) < 2 && b.left > a.right; })()`));
    check('R3 D4: split buttons match the search field height', await page.eval(`(() => { const s = document.querySelector('.split-grade').getBoundingClientRect().height, f = document.querySelector('.tools .mud-input-control .mud-input').getBoundingClientRect().height; return Math.abs(s - f) <= 4; })()`), await page.eval(`document.querySelector('.split-grade').getBoundingClientRect().height + ' vs ' + document.querySelector('.tools .mud-input-control .mud-input').getBoundingClientRect().height`));
    const cnt = { all: N, select: data.models.filter(m => /^Select/.test(m.choice?.verdict_label || '')).length, choice: data.models.filter(m => /^Choice/.test(m.choice?.verdict_label || '')).length, prime: data.models.filter(m => m.prime2k).length };
    await page.mouse('.split-grade .mud-menu-icon-button-activator');
    await page.waitFor(`!!document.querySelector('.mud-popover-open .grade-item-all')`, 5000); await sleep(400);
    const gItems = await page.eval(`Array.from(document.querySelectorAll('.mud-popover-open .split-item')).map(e => e.textContent.replace(/\\s+/g, ' ').trim()).join(' | ')`);
    check('R3 D4: grade menu opens with All, Select, Choice, Prime and their counts', gItems === `All ${cnt.all} | Select ${cnt.select} | Choice ${cnt.choice} | Prime ${cnt.prime}`, gItems);
    check('R3 D4: menu items are menuitems; the toggle reports expanded', await page.eval(`Array.from(document.querySelectorAll('.mud-popover-open .split-item')).every(e => e.getAttribute('role') === 'menuitem')`) && (await page.eval(`document.querySelector('.split-grade .mud-menu-icon-button-activator').getAttribute('aria-expanded')`)) === 'true');
    await page.eval(`document.querySelector('.split-grade').scrollIntoView({ block: 'center' })`); await sleep(300);
    await page.shot(out + 'r3-split-grade-open.png');
    await page.eval(`document.querySelector('.mud-popover-open .grade-item-choice').click()`); await sleep(600);
    check('R3 D4: picking Choice filters and the label follows', (await page.eval(count('.mcard'))) === cnt.choice && (await page.eval(splitLabel('grade'))) === `Grade: Choice (${cnt.choice})` && (await page.eval(text('.count'))) === `Showing ${cnt.choice} of ${N}.`, await page.eval(splitLabel('grade')) + ' / ' + await page.eval(text('.count')));
    await page.mouse('.split-grade .mud-split-button-primary'); await sleep(600);
    check('R3 D4: the grade primary button resets to All', (await page.eval(count('.mcard'))) === N && (await page.eval(splitLabel('grade'))) === `Grade: All (${N})`, await page.eval(splitLabel('grade')));
    await pickSplit('grade', 'prime');
    check('R3 D4: Prime means in PRIME-2K, as the old chip', (await page.eval(count('.mcard'))) === cnt.prime && (await page.eval(splitLabel('grade'))) === `Grade: Prime (${cnt.prime})`, await page.eval(splitLabel('grade')));
    await page.eval(`window.scrollTo(0, 0)`);
    await page.eval(`Array.from(document.querySelectorAll('.tally')).find(e => e.textContent.includes('Select')).click()`); await sleep(600);
    check('R3 D4: the hero tally still sets the grade and the split label follows', (await page.eval(splitLabel('grade'))) === `Grade: Select (${cnt.select})` && (await page.eval(count('.mcard'))) === cnt.select, await page.eval(splitLabel('grade')));
    await page.mouse('.split-grade .mud-split-button-primary'); await sleep(500);
    // the VRAM split button on live data
    await page.mouse('.split-vram .mud-menu-icon-button-activator');
    await page.waitFor(`!!document.querySelector('.mud-popover-open .vram-item-0')`, 5000); await sleep(400);
    const vItems = await page.eval(`Array.from(document.querySelectorAll('.mud-popover-open .split-item')).map(e => e.textContent.replace(/\\s+/g, ' ').trim()).join(' | ')`);
    check('R3 D4: VRAM menu offers Any, 32 GB, 64 GB, 128 GB', /^Any \d+ \| 32 GB \d+ \| 64 GB \d+ \| 128 GB \d+$/.test(vItems), vItems);
    await page.shot(out + 'r3-split-vram-open.png');
    await page.eval(`document.querySelector('.mud-popover-open .vram-item-64').click()`); await sleep(600);
    if (measuredLive === 0) {
      check('R3 D4: VRAM filter with nothing measured: the empty state says so', (await page.eval(count('.mcard'))) === 0 && (await page.eval(text('.empty'))).startsWith('No build has a Min VRAM measurement yet.') && (await page.eval(splitLabel('vram'))) === 'VRAM: fits 64 GB', await page.eval(text('.empty')));
      await pickSplit('grade', 'choice');
      await page.eval(`document.querySelector('.empty button').click()`); await sleep(600);
      check('R3 D4: "Show all models" resets both filters', (await page.eval(count('.mcard'))) === N && (await page.eval(splitLabel('vram'))) === 'VRAM: any' && (await page.eval(splitLabel('grade'))) === `Grade: All (${N})`);
    } else {
      await page.mouse('.split-vram .mud-split-button-primary'); await sleep(500);
    }
  }
  /* Round 3: Min VRAM fixture (results.json edited; the live file is restored after) */
  {
    const before3 = readFileSync(file);
    try {
      const fx = JSON.parse(before3.toString('utf8'));
      const mem = (min, w, e, c) => ({ min_gb_128k: min, weights_gb: w, extras_gb: e, context_gb: c, measured_at: '2026-12-11T21:05:00Z', engine_settings: 'halogen 0.21.0 ht43, ctx 131072, 1 slot' });
      const MK = { qwen: mem(64, 20, 4, 40), stock: mem(23.5, 14, 1.5, 8), twa: mem(64.04, 20, 4, 40.04), ta: mem(32.000000001, 10, 2, 20), [fx.models.at(-1).key]: mem(100.2, 60, 2.2, 38) };
      for (const m of fx.models) m.memory = MK[m.key] || null;
      writeFileSync(file, JSON.stringify(fx));
      await page.send('Network.setCacheDisabled', { cacheDisabled: true });
      await page.size(1440, 900);
      await page.goto('about:blank'); await sleep(300);
      await page.goto(base); await page.waitFor(ready, 60000); await sleep(2300);
      const v = k => page.eval(`(() => { const c = Array.from(document.querySelectorAll('.card-link')).find(a => a.getAttribute('href').endsWith('#m=' + ${JSON.stringify(k)})); return c?.querySelector('.vram-v')?.textContent.trim() ?? 'none'; })()`);
      check('R3 D2: fixture values on the card row ("64 GB", "23.5 GB", "100.2 GB"); others "not measured"', (await v('qwen')) === '64 GB' && (await v('stock')) === '23.5 GB' && (await v(fx.models.at(-1).key)) === '100.2 GB' && (await v('flint11')) === 'not measured', [await v('qwen'), await v('stock'), await v('flint11')].join(' / '));
      check('Fix 6: 32.000000001 GB shows "32.1 GB" (up to the tenth) and is not in the 32 GB filter', (await v('ta')) === '32.1 GB', await v('ta'));
      check('Fix 4: 64.04 GB rounds UP to "64.1 GB" (never shown as fitting 64 GB)', (await v('twa')) === '64.1 GB', await v('twa'));
      check('R3 D2: the value is right-aligned on the row, the label left', await page.eval(`(() => { const r = document.querySelector('.mcard .vram-row'), l = r.querySelector('.vram-l').getBoundingClientRect(), x = r.querySelector('.vram-v').getBoundingClientRect(), b = r.getBoundingClientRect(); return l.left - b.left < 2 && b.right - x.right < 2; })()`));
      await page.eval(`document.querySelector('.card-link').scrollIntoView({ block: 'center' })`); await sleep(400);
      await page.shot(out + 'r3-card-row.png');
      // order
      await page.mouse('.tools .mud-select .mud-input-control'); await sleep(600);
      await page.eval(`Array.from(document.querySelectorAll('.mud-popover-open .mud-list-item')).find(e => e.textContent.trim() === 'VRAM required')?.click()`); await sleep(600);
      const order = await page.eval(`Array.from(document.querySelectorAll('.mcard h3')).map(e => e.textContent.trim())`);
      const want = [...fx.models].map((m, i) => ({ m, i })).sort((a, b) => ((a.m.memory ? 0 : 1) - (b.m.memory ? 0 : 1)) || ((a.m.memory?.min_gb_128k ?? 0) - (b.m.memory?.min_gb_128k ?? 0)) || (a.i - b.i)).map(x => x.m.name);
      check('R3 D3: "VRAM required" sorts smallest first, unmeasured after, file order among ties', JSON.stringify(order) === JSON.stringify(want) && order[0] === fx.models.find(m => m.key === 'stock').name, order.slice(0, 4).join(' | '));
      // filter
      await pickSplit('vram', '32');
      check('R3 D4: VRAM 32 GB shows only measured builds that fit', (await page.eval(count('.mcard'))) === 1 && (await page.eval(text('.mcard h3'))) === fx.models.find(m => m.key === 'stock').name && (await page.eval(splitLabel('vram'))) === 'VRAM: fits 32 GB', await page.eval(splitLabel('vram')));
      await pickSplit('vram', '64');
      check('R3 D4: VRAM 64 GB: 3 builds (64.04 shows 64.1 and is out); unmeasured are hidden', (await page.eval(count('.mcard'))) === 3 && (await page.eval(text('.count'))) === `Showing 3 of ${N}.`, await page.eval(text('.count')));
      await pickSplit('grade', 'prime');
      check('R3 D4: grade and VRAM filters combine', (await page.eval(count('.mcard'))) === 1 && (await page.eval(text('.mcard h3'))) === fx.models.find(m => m.key === 'qwen').name, await page.eval(count('.mcard')));
      await pickSplit('vram', '32');
      check('R3 D4: a filter with no match keeps the old empty-state wording', (await page.eval(text('.empty'))).startsWith('No model matches in this filter.'), await page.eval(text('.empty')));
      await page.mouse('.split-vram .mud-split-button-primary'); await sleep(600);
      check('R3 D4: the VRAM primary button resets to any', (await page.eval(splitLabel('vram'))) === 'VRAM: any' && (await page.eval(count('.mcard'))) === cnt3(fx, 'prime'), await page.eval(splitLabel('vram')));
      await page.mouse('.split-grade .mud-split-button-primary'); await sleep(500);
      // dialog Build list
      await page.goto('about:blank'); await sleep(300);
      await page.goto(base + '#m=qwen'); await page.waitFor(count('.model-dlg') + ' > 0', 60000); await sleep(1200);
      const build = await page.eval(`Array.from(document.querySelectorAll('.model-dlg .sec:last-of-type .spec tr')).map(r => r.querySelector('th').textContent.trim() + ': ' + r.querySelector('td').textContent.trim())`);
      const vr = build.find(r => r.startsWith('Min VRAM (128k, 1x): ')) || '';
      check('R3 D5: dialog Build list ends with Min VRAM and its parts', build.at(-2) === vr && /^Min VRAM \(128k, 1x\): 64 GB \(weights 20 GB \+ extras 4 GB \+ one 128K context 40 GB; measured Dec 1[12], \d+:05 [AP]M\)$/.test(vr) && build.at(-1) === 'Measured with: halogen 0.21.0 ht43, ctx 131072, 1 slot', build.slice(-2).join(' || '));
      check('R3 D5: the one-line note under the Build table', (await page.eval(text('.model-dlg .vram-note'))) === 'Min VRAM: peak memory (GTT+RSS) with weights, extras and one filled 128K context.');
      await page.eval(`document.querySelector('.model-dlg .sec:last-of-type').scrollIntoView({ block: 'center' })`); await sleep(400);
      await page.shot(out + 'r3-dialog-build.png');
      await page.goto('about:blank'); await sleep(300);
      await page.goto(base + '#m=flint11'); await page.waitFor(count('.model-dlg') + ' > 0', 60000); await sleep(1200);
      const b2 = await page.eval(`Array.from(document.querySelectorAll('.model-dlg .sec:last-of-type .spec tr')).map(r => r.querySelector('th').textContent.trim() + ': ' + r.querySelector('td').textContent.trim())`);
      check('R3 D5: an unmeasured build says "not measured" as the last Build row', b2.at(-1) === 'Min VRAM (128k, 1x): not measured', b2.at(-1));
      await page.key('Escape'); await sleep(600);
      // phone filter bar
      await page.size(390, 844, true);
      await page.goto('about:blank'); await sleep(300);
      await page.goto(base); await page.waitFor(ready, 60000); await sleep(2300);
      await page.eval(`document.querySelector('.tools').scrollIntoView({ block: 'start' })`); await sleep(500);
      check('R3 phone: the filter bar fits 390 px (no sideways scroll; both split buttons inside the screen)', await page.eval(`document.documentElement.scrollWidth <= window.innerWidth + 1 && ['.split-grade', '.split-vram'].every(s => document.querySelector(s).getBoundingClientRect().right <= window.innerWidth)`), await page.eval(`document.querySelector('.split-vram').getBoundingClientRect().right + ' / ' + window.innerWidth`));
      await page.shot(out + 'r3-phone-filters.png');
      await page.size(1440, 900);
    } finally {
      writeFileSync(file, before3);
      await page.send('Network.setCacheDisabled', { cacheDisabled: false });
    }
  }

  /* ---- network ---- */
  check('nothing was fetched from another host', page.requests.every(u => u.startsWith('http://127.0.0.1') || u.startsWith('data:') || u.startsWith('about:') || u.startsWith('blob:')), page.requests.filter(u => !u.startsWith('http://127.0.0.1') && !u.startsWith('data:') && !u.startsWith('about:')).slice(0, 3).join(' '));
  check('results.json is asked for by name, next to the page', page.requests.some(u => u === new URL('results.json', base).href));
  check('no console errors', page.errors.length === 0, page.errors.slice(0, 3).join(' | '));
  /* ---- Splash (the approved grading line, 2026-12-11; replaces Round 3 D6). After the console check: these runs block files on purpose. ---- */
  {
    const errs0 = page.errors.length;
    // The markup signature of a splash: every element's tag, classes and own text, in order (Blazor's comment markers are not elements).
    const sig = sel => `(() => { const r = document.querySelector(${JSON.stringify(sel)}); if (!r) return ''; const o = [];
      const walk = e => { o.push(e.tagName.toLowerCase() + '.' + [...e.classList].sort().join('.') + '[' + [...e.attributes].filter(a => a.name !== 'class').map(a => a.name + '=' + JSON.stringify(a.value)).sort().join(',') + ']'
        + Array.from(e.childNodes).filter(n => n.nodeType === 3).map(n => n.textContent.trim()).join('')); for (const c of e.children) walk(c); };
      walk(r); return o.join('|'); })()`;
    const words = sel => `(document.querySelector(${JSON.stringify(sel)})?.textContent || '').replace(/\\s+/g, ' ').trim()`;
    const press = sel => `Array.from(document.querySelectorAll(${JSON.stringify(sel + ' .cell')})).map(c => c.classList[1] + ':' + getComputedStyle(c.querySelector('.press')).animationName + ':' + Number(getComputedStyle(c.querySelector('.press')).opacity).toFixed(2)).join(' ')`;
    const CAP = 'Grading the cuts Select · Choice · Prime';
    const capText = sel => `Array.from(document.querySelector(${JSON.stringify(sel + ' .cap')})?.childNodes || []).map(n => n.textContent.trim()).filter(Boolean).join(' ')`;
    await page.size(1440, 900);
    // 1. before .NET starts: the HTML splash in index.html (the Blazor script is held back)
    await page.send('Network.setBlockedURLs', { urls: ['*blazor.webassembly*'] });
    await page.goto('about:blank'); await sleep(300);
    await page.goto(base); await sleep(1800);
    const preSig = await page.eval(sig('#app > .splash'));
    const pre = await page.eval(press('#app > .splash'));
    check('Splash pre-start (index.html): present, role=status, three stamps landed in order (SELECT, CHOICE, PRIME), inspection mark, caption',
      preSig !== '' && (await page.eval(`document.querySelector('#app > .splash').getAttribute('role')`)) === 'status'
      && pre === 's-select:sp-press:1.00 s-choice:sp-press:1.00 s-prime:sp-press:1.00'
      && (await page.eval(`Array.from(document.querySelectorAll('#app > .splash .press text')).map(t => t.textContent).join(',')`)) === 'SELECT,CHOICE,PRIME'
      && (await page.eval(`Array.from(document.querySelectorAll('#app > .splash .usda text')).map(t => t.textContent.trim()).join(' ')`)) === 'INSPECTED & PASSED · BENCHED ON BOSM5 · EST. 395'
      && (await page.eval(capText('#app > .splash'))) === CAP, pre + ' / ' + await page.eval(capText('#app > .splash')));
    check('Splash pre-start: torn paper strip with the jolt, the #ink filter on the stamps, ghost and spatter',
      (await page.eval(`getComputedStyle(document.querySelector('#app > .splash .line')).animationName`)) === 'sp-jolt'
      && (await page.eval(`getComputedStyle(document.querySelector('#app > .splash .line')).clipPath.startsWith('polygon(')`))
      && (await page.eval(`!!document.querySelector('#app > .splash filter#ink feTurbulence') && getComputedStyle(document.querySelector('#app > .splash .press svg')).filter.includes('#ink')`))
      && (await page.eval(count('#app > .splash .ghost'))) === 3 && (await page.eval(count('#app > .splash .spat i'))) === 13);
    check('Splash pre-start: no "results.json" wording, no inline style attributes',
      !/results\.json/i.test(await page.eval(words('#app'))) && (await page.eval(`document.querySelectorAll('#app [style]').length`)) === 0, await page.eval(words('#app')));
    await page.shot(out + 'splash-prestart.png');
    // 1b. a controlled swap mid-animation, with page.js arriving late (the stamps are already landing when it runs):
    //     swap the index.html splash for a copy the way Blazor does, while PRIME is half-way down, and compare the clocks.
    if (server) {
      slow['/js/page.js'] = 350;
      await page.goto('about:blank'); await sleep(300);
      await page.goto(base);
      await page.waitFor(`!!window.resultsPage`, 20000);
      delete slow['/js/page.js'];
      const mid = await page.eval(`(async () => {
        const app = document.getElementById('app'), old = app.querySelector(':scope > .splash');
        const a = old.querySelector('.s-prime .press').getAnimations()[0];
        const loadedAt = a.currentTime;
        while (a.currentTime < 560) await new Promise(r => requestAnimationFrame(r));
        const before = a.currentTime, tb = document.timeline.currentTime, op = getComputedStyle(old.querySelector('.s-prime .press')).opacity;
        const c = old.cloneNode(true); old.remove(); app.appendChild(c);
        await new Promise(r => requestAnimationFrame(r));
        const b = c.querySelector('.s-prime .press').getAnimations()[0];
        return { loadedAt, before, op, expect: before + (document.timeline.currentTime - tb), got: b.currentTime };
      })()`);
      check('Splash swap mid-animation with a late page.js: the copy continues from the same frame (no stamp lands twice)',
        mid.loadedAt > 250 && mid.before < 790 && Number(mid.op) < 1 && Math.abs(mid.got - mid.expect) < 25, JSON.stringify(mid));
    } else {
      check('Splash swap mid-animation with a late page.js (needs the self-served site)', false, 'URL argument given');
    }
    // 1c. no JavaScript: the splash is hidden and the noscript notice shows
    await page.send('Emulation.setScriptExecutionDisabled', { value: true });
    await page.goto('about:blank'); await sleep(300);
    await page.goto(base); await sleep(1200);
    const nojs = await page.send('Runtime.evaluate', { expression: `getComputedStyle(document.querySelector('#app > .splash')).display + '|' + (document.querySelector('noscript > .boot')?.textContent || '').replace(/\\s+/g, ' ').trim() + '|' + (document.querySelector('noscript > .boot')?.getBoundingClientRect().height || 0)`, returnByValue: true });
    await page.shot(out + 'splash-nojs.png');
    await page.send('Emulation.setScriptExecutionDisabled', { value: false });
    const [nd, nt, nh] = String(nojs.result?.value || '').split('|');
    check('Splash without JavaScript: hidden, and the "needs JavaScript" notice shows', nd === 'none' && nt.startsWith('This page needs JavaScript') && Number(nh) > 0, nojs.result?.value);
    await page.send('Network.setBlockedURLs', { urls: [] });

    // 2. .NET running, results.json held (Fetch pauses it): Home.razor draws the SAME splash and carries the animation clock over
    await page.send('Fetch.enable', { patterns: [{ urlPattern: '*results.json*', requestStage: 'Request' }] });
    const probe = await page.send('Page.addScriptToEvaluateOnNewDocument', { source: `(() => {
      const t = { first: null, swap: null };
      window.__splash = t;
      const mo = new MutationObserver(() => {
        const s = document.querySelector('#app .splash');
        if (!s || s === t.first || t.swap) return;
        t.swap = true; requestAnimationFrame(() => { const a = s.querySelector('.line').getAnimations()[0];
          t.at = document.timeline.currentTime; t.cur = a ? a.currentTime : null; t.op = getComputedStyle(s.querySelector('.press')).opacity; });
      });
      document.addEventListener('DOMContentLoaded', () => { if (!document.getElementById('app')) return; t.first = document.querySelector('#app > .splash'); const a = t.first && t.first.querySelector('.line').getAnimations()[0];
        if (a) { if (a.startTime !== null) t.t0 = a.startTime; else a.ready.then(x => { t.t0 = x.startTime; }); }
        mo.observe(document.getElementById('app'), { childList: true, subtree: true }); });
    })();` });
    await page.goto('about:blank'); await sleep(300);
    await page.goto(base);
    await page.waitFor(`!!document.querySelector('.mud-main-content .splash')`, 60000); await sleep(800);
    await page.send('Page.removeScriptToEvaluateOnNewDocument', { identifier: probe.identifier });
    const liveSig = await page.eval(sig('.mud-main-content .splash'));
    check('Splash while results.json is delayed: Home.razor renders the same markup as index.html', liveSig !== '' && liveSig === preSig,
      liveSig === preSig ? (liveSig.split('|').length + ' elements') : 'first difference at element ' + liveSig.split('|').findIndex((x, i) => x !== preSig.split('|')[i]));
    const sw = await page.eval(`(() => { const t = window.__splash; return t ? { t0: t.t0, at: t.at, cur: t.cur, op: t.op } : null; })()`);
    check('Splash swap (real Blazor boot): the Blazor copy picks up the clock (no stamp lands twice)', sw && sw.cur !== null && Number.isFinite(sw.t0) && Math.abs(sw.cur - (sw.at - sw.t0)) < 25, JSON.stringify(sw) + (sw && sw.cur < 1100 ? ' (mid-animation)' : ' (after the stamps landed)'));
    check('Splash while loading: role=status, caption, no app bar, no "results.json" wording, no cards',
      (await page.eval(`document.querySelector('.mud-main-content .splash').getAttribute('role')`)) === 'status' && (await page.eval(capText('.mud-main-content .splash'))) === CAP
      && (await page.eval(count('.top'))) === 0 && !/results\.json/i.test(await page.eval(`document.body.innerText`)) && (await page.eval(count('.mcard'))) === 0,
      await page.eval(`document.body.innerText.replace(/\\s+/g, ' ').slice(0, 120)`));
    await page.shot(out + 'splash-light.png');
    // dark
    await page.send('Emulation.setEmulatedMedia', { features: [{ name: 'prefers-color-scheme', value: 'dark' }] });
    await sleep(900);
    check('Splash dark mode: theme background and the dark Choice ink',
      (await page.eval(`getComputedStyle(document.querySelector('.splash')).backgroundColor`)) === 'rgb(20, 19, 24)'
      && (await page.eval(`getComputedStyle(document.querySelector('.splash .s-choice .press .o')).fill`)) === 'rgb(188, 169, 248)',
      await page.eval(`getComputedStyle(document.querySelector('.splash')).backgroundColor + ' ' + getComputedStyle(document.querySelector('.splash .s-choice .press .o')).fill`));
    await page.shot(out + 'splash-dark.png');
    // phone
    await page.send('Emulation.setEmulatedMedia', { features: [{ name: 'prefers-color-scheme', value: 'light' }] });
    await page.size(390, 844, true); await sleep(600);
    check('Splash phone (390 px): fits, no sideways scroll', await page.eval(`document.documentElement.scrollWidth <= window.innerWidth + 1 && document.querySelector('.splash .line').getBoundingClientRect().right <= window.innerWidth`),
      await page.eval(`document.querySelector('.splash .line').getBoundingClientRect().right + ' / ' + window.innerWidth`));
    await page.shot(out + 'splash-phone.png');
    await page.size(1440, 900); await sleep(300);
    // reduced motion: the final frame, still
    await page.send('Emulation.setEmulatedMedia', { features: [{ name: 'prefers-color-scheme', value: 'light' }, { name: 'prefers-reduced-motion', value: 'reduce' }] });
    await page.eval(`document.querySelector('.splash').getAnimations({ subtree: true }).forEach(a => { a.cancel(); a.play(); })`); await sleep(400);
    check('Splash reduced motion: the final frame (all three stamps and the mark), no spatter or shadow, caption',
      (await page.eval(press('.splash'))) === 's-select:none:1.00 s-choice:none:1.00 s-prime:none:1.00'
      && Number(await page.eval(`getComputedStyle(document.querySelector('.splash .usda')).opacity`)) > .7
      && (await page.eval(`getComputedStyle(document.querySelector('.splash .spat')).display`)) === 'none'
      && (await page.eval(`getComputedStyle(document.querySelector('.splash .press')).animationName`)) === 'none'
      && Math.abs(Number(await page.eval(`getComputedStyle(document.querySelector('.splash .ghost')).opacity`)) - .09) < .01
      && (await page.eval(capText('.splash'))) === CAP, await page.eval(press('.splash')));
    await page.shot(out + 'splash-reduced-motion.png');
    await page.send('Emulation.setEmulatedMedia', { features: [{ name: 'prefers-color-scheme', value: 'light' }] });
    // the page never waits on the animation: restart the stamps, then let results.json through mid-animation
    await page.eval(`document.querySelector('.splash').getAnimations({ subtree: true }).forEach(a => { a.currentTime = 0; })`);
    const t1 = Date.now();
    await page.send('Fetch.disable');
    await page.waitFor(ready, 60000);
    const dt = Date.now() - t1;
    check('Splash: once results.json arrives the page renders at once, even mid-animation', (await page.eval(count('.mcard'))) === N && (await page.eval(count('.splash'))) === 0 && dt < 1500, dt + ' ms');

    // 3. error: no saved copy and results.json 404 (test-only build, tools/build-nosnap.sh)
    if (nosnapBase) {
      await page.goto('about:blank'); await sleep(300);
      await page.goto(nosnapBase);
      await page.waitFor(`!!document.querySelector('.splash.err')`, 60000); await sleep(1600);
      const st = await page.eval(`fetch(new URL('results.json', location.href), { cache: 'no-store' }).then(r => r.status)`);
      check('Splash error (results.json 404, no saved copy): the 86\'d stamp, caption, Try again, role=status',
        st === 404 && (await page.eval(words('.splash.err .k86'))) === '86’d' && Number(await page.eval(`getComputedStyle(document.querySelector('.splash.err .k86')).opacity`)) > .9
        && (await page.eval(capText('.splash.err'))) === 'The kitchen’s out of results results.json didn’t come back. Try again shortly.'
        && (await page.eval(words('.splash.err .retry'))) === 'Try again' && (await page.eval(`document.querySelector('.splash.err').getAttribute('role')`)) === 'status'
        && (await page.eval(count('.top'))) === 0, st + ' ' + await page.eval(words('.splash.err')));
      await page.shot(out + 'splash-error.png');
      const asked = page.requests.filter(u => u.includes('results.json')).length;
      await page.click('.splash.err .retry'); await sleep(400);
      const cooling = await page.eval(`document.querySelector('.splash.err .retry').disabled`);
      await sleep(2200);
      check('Splash error: Try again reads results.json again (button held for 2 s per click), and stays on the 86\'d screen while it is missing',
        page.requests.filter(u => u.includes('results.json')).length > asked && cooling === true && (await page.eval(`document.querySelector('.splash.err .retry').disabled`)) === false
        && (await page.eval(count('.splash.err .k86'))) === 1, 'disabled at 0.4 s: ' + cooling);
    } else {
      check('Splash error screen (needs NOSNAP_BASE from tools/build-nosnap.sh)', false, 'NOSNAP_BASE not set');
    }
    const extra = page.errors.slice(errs0);
    check('Splash runs: only the intended blocked/404 requests logged errors', extra.every(e => /blazor\.webassembly|results\.json|404|ERR_BLOCKED/i.test(e)), extra.slice(0, 3).join(' | '));
  }
} catch (e) {
  check('script ran to the end', false, e.message);
} finally {
  writeFileSync(here + 'verification.json', JSON.stringify({ base, when: new Date().toISOString(), passed: results.filter(r => r.pass).length, failed: results.filter(r => !r.pass).length, results, consoleErrors: page.errors }, null, 1));
  await page.close();
  if (server) server.close();
}
const failed = results.filter(r => !r.pass).length;
console.log(`\n${results.length - failed} passed, ${failed} failed`);
process.exit(failed ? 1 : 0);
