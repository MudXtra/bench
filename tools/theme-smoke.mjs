// Browser smoke for the System / Light / Dark colour choice. Serves a built site folder, drives headless Chrome with the existing CDP
// driver, and checks that MudBlazor's palette, <html data-theme>, the custom tokens and the native colour-scheme always agree.
//   node tools/theme-smoke.mjs [site-dir] [--core]     default site-dir: publish/wwwroot (no results.json: the saved copy inside the app is used)
//   --core   run only the core probe, which needs no menu: a stored choice must win over the operating system on load.
// Evidence goes to $EVIDENCE (screenshots and theme-smoke.json). Exit code 1 if any check fails.
import { launch, sleep } from './cdp.mjs';
import { createServer } from 'node:http';
import { readFileSync, statSync, mkdirSync, writeFileSync } from 'node:fs';
import { extname, normalize, join, resolve } from 'node:path';

const here = new URL('..', import.meta.url).pathname;
const args = process.argv.slice(2);
const coreOnly = args.includes('--core');
const siteDir = resolve(args.find(a => !a.startsWith('--')) || here + 'publish/wwwroot') + '/';
const evidence = process.env.EVIDENCE ? resolve(process.env.EVIDENCE) + '/' : '';
if (evidence) mkdirSync(evidence, { recursive: true });
const TYPES = { '.html': 'text/html; charset=utf-8', '.js': 'text/javascript', '.mjs': 'text/javascript', '.css': 'text/css', '.json': 'application/json', '.wasm': 'application/wasm', '.png': 'image/png', '.svg': 'image/svg+xml', '.dat': 'application/octet-stream', '.pdb': 'application/octet-stream' };
const port = Number(process.env.SITE_PORT || 8481), cdpPort = Number(process.env.CDP_PORT || 9344);
const mount = process.env.MOUNT || '';  // e.g. /nested/deeper/ serves the same folder from a nested static URL
const server = createServer((q, r) => {
  let p = decodeURIComponent(new URL(q.url, 'http://x').pathname);
  if (mount) { if (!p.startsWith(mount)) { r.writeHead(404); r.end(); return; } p = '/' + p.slice(mount.length); }
  if (p.endsWith('/')) p += 'index.html';
  const f = normalize(join(siteDir, p));
  let ok = f.startsWith(siteDir); try { ok = ok && statSync(f).isFile(); } catch { ok = false; }
  if (!ok) { r.writeHead(404); r.end('not found'); return; }
  r.writeHead(200, { 'content-type': TYPES[extname(f)] || 'application/octet-stream', 'cache-control': 'no-store' });
  r.end(readFileSync(f));
});
await new Promise((ok, bad) => { server.once('error', bad); server.listen(port, '127.0.0.1', ok); });
const url = `http://127.0.0.1:${port}${mount || '/'}index.html`;

const results = [];
// Serving a bare publish folder has no results.json and no showcase images; the app falls back on purpose, so those 404s are not errors.
const EXPECTED_404 = /status of 404.*\/(results\.json|showcase\/)/;
const realErrors = () => page.errors.filter(e => !EXPECTED_404.test(e));
const check = (name, pass, detail = '') => { results.push({ name, pass: !!pass, detail: String(detail) }); console.log((pass ? 'PASS ' : 'FAIL ') + name + (detail ? '  [' + detail + ']' : '')); };
const DARK_BG = '#141318', LIGHT_BG = '#F1F1ED', DARK_TOKEN = '#8CC79A', LIGHT_TOKEN = '#2F6B3A';
const profile = `${here}.chrome-profile-theme-${cdpPort}`;
const page = await launch({ port: cdpPort, profile });
const sleepMs = sleep;

// What every layer says right now.
const READ = `(() => {
  const r = document.documentElement, cs = getComputedStyle(r);
  // MudBlazor writes --mud-palette-* as rgba(r,g,b,a); the custom tokens are hex. Compare everything as upper-case #RRGGBB.
  const up = v => { v = v.trim(); const m = v.match(/^rgba?\\(\\s*(\\d+)\\s*,\\s*(\\d+)\\s*,\\s*(\\d+)/i); return (m ? '#' + [m[1], m[2], m[3]].map(n => (+n).toString(16).padStart(2, '0')).join('') : v).toUpperCase(); };
  const bg = up(cs.getPropertyValue('--mud-palette-background')), tok = up(cs.getPropertyValue('--prime-hi'));
  let stored = 'unreadable'; try { stored = localStorage.getItem('bench.theme'); } catch (e) { }
  const btn = document.querySelector('.theme-menu button');
  return { choice: r.getAttribute('data-theme-choice'), theme: r.getAttribute('data-theme'), mud: bg === ${JSON.stringify(DARK_BG)} ? 'dark' : bg === ${JSON.stringify(LIGHT_BG)} ? 'light' : 'other:' + bg,
    token: tok === ${JSON.stringify(DARK_TOKEN)} ? 'dark' : tok === ${JSON.stringify(LIGHT_TOKEN)} ? 'light' : 'other:' + tok, native: cs.colorScheme, meta: document.querySelector('meta[name=color-scheme]')?.content,
    body: getComputedStyle(document.body).backgroundColor, stored, label: btn?.getAttribute('aria-label') || null, ready: !!document.querySelector('.rows .row') };
})()`;
const state = () => page.eval(READ);
const agree = (s, want) => s.theme === want && s.mud === want && s.token === want && s.native === want && s.meta === want;
async function settle(want, ms = 4000) {
  const t = Date.now(); let s;
  while (Date.now() - t < ms) { s = await state(); if (agree(s, want)) return s; await sleepMs(80); }
  return s;
}
async function load(os, { storage, clear = true, throwing = false } = {}) {
  await page.os(os === 'dark');
  await page.goto('about:blank'); await sleepMs(100);
  await page.send('Page.removeScriptToEvaluateOnNewDocument', { identifier: load.hook || '0' }).catch(() => { });
  const src = (throwing
    ? `(() => { const boom = () => { throw new DOMException('blocked', 'SecurityError'); }; Object.defineProperty(window, 'localStorage', { configurable: true, get: boom }); })();`
    : `(() => { try { ${clear ? `localStorage.removeItem('bench.theme');` : ''} ${storage !== undefined ? `localStorage.setItem('bench.theme', ${JSON.stringify(storage)});` : ''} } catch (e) { } })();`);
  const r = await page.send('Page.addScriptToEvaluateOnNewDocument', { source: src });
  load.hook = r.identifier;
  await page.goto(url);
  await page.waitFor(`document.querySelectorAll('.rows .row').length > 0`, 60000);
}
async function pick(label) {  // real pointer open, real click on the item
  await page.mouse('.theme-menu button');
  await page.waitFor(`!!document.querySelector('.mud-popover-open .theme-item')`, 5000);
  await sleepMs(500);  // let the popover finish opening: a click during the open transition lands where the item no longer is
  const ok = await page.mouse(`.mud-popover-open .theme-item-${label}`);
  await page.waitFor(`!document.querySelector('.mud-popover-open .theme-item')`, 5000);
  return ok;
}
const names = ['system', 'light', 'dark'];

try {
  await page.size(1440, 900);

  // ---- core probe (needs no menu): a stored choice beats the operating system on load ----
  await load('dark', { storage: 'light' });
  let s = await settle('light');
  check('core: stored light + OS dark loads light', agree(s, 'light'), JSON.stringify(s));
  await load('light', { storage: 'dark' });
  s = await settle('dark');
  check('core: stored dark + OS light loads dark', agree(s, 'dark'), JSON.stringify(s));
  if (!coreOnly) {
    // ---- no stored choice: System follows both OS settings, live ----
    for (const os of ['light', 'dark']) {
      await load(os);
      s = await settle(os);
      check(`no stored choice, OS ${os}: System, ${os}`, agree(s, os) && s.choice === 'system' && s.label === 'Colour theme: System', JSON.stringify(s));
      await page.os(os !== 'dark');
      s = await settle(os === 'dark' ? 'light' : 'dark');
      check(`System follows the OS live (${os} -> ${os === 'dark' ? 'light' : 'dark'})`, agree(s, os === 'dark' ? 'light' : 'dark'), JSON.stringify(s));
      await page.os(os === 'dark');
      s = await settle(os);
      check(`System follows the OS live (and back to ${os})`, agree(s, os), JSON.stringify(s));
    }
    // ---- forced choices under both OS settings, OS changes, and switching back ----
    for (const [choice, resolved] of [['light', 'light'], ['dark', 'dark']]) {
      for (const os of ['light', 'dark']) {
        await load(os);
        check(`${choice}/OS ${os}: menu choice applied`, await pick(choice));
        s = await settle(resolved);
        check(`${choice}/OS ${os}: palette, root, tokens, native agree`, agree(s, resolved) && s.choice === choice && s.stored === choice && s.label === `Colour theme: ${choice[0].toUpperCase() + choice.slice(1)}`, JSON.stringify(s));
        for (const flip of [os !== 'dark', os === 'dark', os !== 'dark']) {
          await page.os(flip); await sleepMs(400);
          s = await state();
          if (!agree(s, resolved)) break;
        }
        check(`${choice}/OS ${os}: three OS changes never flip it`, agree(s, resolved) && s.choice === choice, JSON.stringify(s));
        const osNow = await page.eval(`matchMedia('(prefers-color-scheme: dark)').matches`);
        await page.os(os === 'dark'); await sleepMs(200);
        const target = os;  // return to System while the OS shows `os`
        check(`${choice}/OS ${os}: back to System`, await pick('system'));
        s = await settle(target, 2000);
        check(`${choice}/OS ${os}: System re-reads the OS at once (${target})`, agree(s, target) && s.choice === 'system' && s.stored === 'system', JSON.stringify({ osNow, ...s }));
        // After returning, System must follow the OS again, once.
        await page.os(target !== 'dark');
        s = await settle(target === 'dark' ? 'light' : 'dark');
        check(`${choice}/OS ${os}: System follows the OS again after the return`, agree(s, target === 'dark' ? 'light' : 'dark'), JSON.stringify(s));
      }
    }
    // ---- persistence across reload for all three modes (forced ones under the opposite OS) ----
    for (const [choice, os, resolved] of [['system', 'dark', 'dark'], ['system', 'light', 'light'], ['light', 'dark', 'light'], ['dark', 'light', 'dark']]) {
      await load(os, { storage: choice });
      s = await settle(resolved);
      check(`reload keeps ${choice} (OS ${os})`, agree(s, resolved) && s.choice === choice && s.stored === choice, JSON.stringify(s));
      await page.eval('location.reload()');
      await page.waitFor(`document.querySelectorAll('.rows .row').length > 0`, 60000);
      s = await settle(resolved);
      check(`second reload keeps ${choice} (OS ${os})`, agree(s, resolved) && s.choice === choice, JSON.stringify(s));
    }
    // ---- invalid and unusable storage ----
    for (const bad of ['purple', '', 'DARK', '{"theme":"dark"}']) {
      await load('dark', { storage: bad });
      s = await settle('dark');
      check(`invalid stored value ${JSON.stringify(bad)} acts as System (OS dark)`, agree(s, 'dark') && s.choice === 'system' && realErrors().length === 0, JSON.stringify(s));
    }
    await load('dark', { throwing: true });
    s = await settle('dark');
    check('localStorage getter throws: boots as System, no errors', agree(s, 'dark') && s.choice === 'system' && realErrors().length === 0, JSON.stringify({ choice: s.choice, errors: realErrors() }));
    check('localStorage throws: Light chosen in memory', await pick('light'));
    s = await settle('light');
    check('localStorage throws: choice stays Light (not reverted), controls and scores still work', agree(s, 'light') && s.choice === 'light' && (await page.eval(`document.querySelectorAll('.mcard').length`)) > 0, JSON.stringify({ choice: s.choice, theme: s.theme, mud: s.mud }));
    await page.os(false); await sleepMs(300); await page.os(true); await sleepMs(300);
    s = await state();
    check('localStorage throws: forced Light survives OS changes', agree(s, 'light'), JSON.stringify(s));
    // write-only failure
    await page.os(true);
    await page.goto('about:blank'); await sleepMs(100);
    await page.send('Page.removeScriptToEvaluateOnNewDocument', { identifier: load.hook }).catch(() => { });  // drop the throwing-getter hook first
    const w = await page.send('Page.addScriptToEvaluateOnNewDocument', { source: `Storage.prototype.setItem = function () { throw new DOMException('quota', 'QuotaExceededError'); }; try { localStorage.removeItem('bench.theme'); } catch (e) { }` });
    load.hook = w.identifier;
    await page.goto(url); await page.waitFor(`document.querySelectorAll('.rows .row').length > 0`, 60000);
    check('setItem throws: Light chosen', await pick('light'));
    s = await settle('light');
    check('setItem throws: choice applies and stays', agree(s, 'light') && s.choice === 'light' && s.stored === null, JSON.stringify(s));
    check('no console errors across the run', realErrors().length === 0, realErrors().join(' | ').slice(0, 300));
    page.errors.length = 0;

    // ---- keyboard: open, move, choose, close ----
    await load('light');
    await page.eval(`document.querySelector('.theme-menu button').focus()`);
    await page.key('Enter');
    let opened = false; try { await page.waitFor(`!!document.querySelector('.mud-popover-open .theme-item')`, 3000); opened = true; } catch { }
    check('keyboard: Enter on the focused control opens the menu', opened);
    await page.key('Escape'); await sleepMs(400);
    check('keyboard: Escape closes the menu', !(await page.eval(`!!document.querySelector('.mud-popover-open .theme-item')`)));
    const focusBack = await page.eval(`document.activeElement === document.querySelector('.theme-menu button') || !!document.activeElement?.closest('.theme-menu')`);
    check('keyboard: focus returns to the control after Escape', focusBack, await page.eval(`document.activeElement?.outerHTML.slice(0, 80)`));
    await page.key('Enter');
    try { await page.waitFor(`!!document.querySelector('.mud-popover-open .theme-item')`, 3000); } catch { }
    for (const k of ['ArrowDown', 'ArrowDown', 'Enter']) { await page.key(k); await sleepMs(150); }  // System -> Light -> Dark (first ArrowDown lands on System)
    await sleepMs(500);
    s = await state();
    check('keyboard: Arrow keys + Enter pick a choice', s.choice !== 'system' && agree(s, s.theme), JSON.stringify(s));
    const names3 = await page.eval(`(() => { document.querySelector('.theme-menu button').click(); return null; })()`);
    await sleepMs(500);
    const items = await page.eval(`[...document.querySelectorAll('.mud-popover-open .theme-item')].map(e => ({ t: e.textContent.trim(), role: e.getAttribute('role'), checked: e.getAttribute('aria-checked'), icon: e.querySelector('svg')?.getAttribute('style') ?? '' }))`);
    check('menu: three labelled items System, Light, Dark with exactly one checked', JSON.stringify(items.map(i => i.t)) === '["System","Light","Dark"]' && items.filter(i => i.checked === 'true').length === 1, JSON.stringify(items));
    if (evidence) await page.shot(evidence + 'menu-open-1440.png');
    await page.key('Escape'); await sleepMs(300);

    // ---- 390px: no horizontal overflow, bar parts do not overlap ----
    for (const [os, choice] of [['light', 'light'], ['dark', 'dark'], ['dark', 'system']]) {
      await load(os, { storage: choice });
      await page.size(390, 844, true); await sleepMs(500);
      const g = await page.eval(`(() => {
        const r = e => { const b = e.getBoundingClientRect(); return { l: b.left, t: b.top, r: b.right, b: b.bottom }; };
        const parts = ['.top .brand', '.top-nav', '.theme-menu', '.top .sync'].map(sel => [sel, document.querySelector(sel)]).filter(x => x[1]).map(([sel, e]) => [sel, r(e)]);
        const hit = (a, b) => a.l < b.r - 0.5 && b.l < a.r - 0.5 && a.t < b.b - 0.5 && b.t < a.b - 0.5;
        const overlaps = []; for (let i = 0; i < parts.length; i++) for (let j = i + 1; j < parts.length; j++) if (hit(parts[i][1], parts[j][1])) overlaps.push(parts[i][0] + '/' + parts[j][0]);
        return { sw: document.documentElement.scrollWidth, iw: innerWidth, overlaps, parts: Object.fromEntries(parts.map(([k, v]) => [k, [Math.round(v.l), Math.round(v.t), Math.round(v.r), Math.round(v.b)]])) };
      })()`);
      check(`390px ${choice}/OS ${os}: no horizontal page overflow and no overlap in the bar`, g.sw <= g.iw && g.overlaps.length === 0, JSON.stringify(g));
      if (evidence) await page.shot(`${evidence}top-390-${choice}-os-${os}.png`);
      await page.size(1440, 900); await sleepMs(200);
    }

    // ---- same cards and detail wording in every mode ----
    const texts = {};
    for (const [os, choice] of [['light', 'system'], ['dark', 'system'], ['light', 'dark'], ['dark', 'light']]) {
      await load(os, { storage: choice });
      texts[os + '/' + choice] = await page.eval(`(() => { const t = e => [...e.querySelectorAll('.mcard')].map(c => c.innerText.replace(/\\s+/g, ' ').trim()).join('|'); return { cards: document.querySelectorAll('.mcard').length, text: t(document.querySelector('main')), grades: (document.querySelector('#grades')?.innerText || '').replace(/\\s+/g, ' ').trim() }; })()`);
    }
    const first = Object.values(texts)[0];
    check('same cards, card text and grades wording in all four mode/OS combinations', Object.values(texts).every(t => t.cards === first.cards && t.text === first.text && t.grades === first.grades) && first.cards > 0, `${first.cards} cards`);
  }
} catch (e) {
  check('smoke run completed', false, e.stack || e.message);
} finally {
  await page.close(); server.close();
}
const failed = results.filter(r => !r.pass);
console.log(`\n${results.length - failed.length}/${results.length} passed${coreOnly ? ' (core probe only)' : ''}`);
if (evidence) writeFileSync(evidence + (coreOnly ? 'theme-smoke-core.json' : 'theme-smoke.json'), JSON.stringify({ site: siteDir, url, results }, null, 1));
process.exit(failed.length ? 1 : 0);
