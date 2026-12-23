// A small Chrome DevTools Protocol driver: no packages, Node's own WebSocket and fetch.
import { spawn } from 'node:child_process';
import { mkdirSync, writeFileSync } from 'node:fs';

export async function launch({ port = 9333, profile, width = 1440, height = 900, dark = false }) {
  mkdirSync(profile, { recursive: true });
  const chrome = spawn('/usr/bin/google-chrome', [
    '--headless=new', '--no-sandbox', '--disable-gpu', '--hide-scrollbars', '--no-first-run', '--disable-extensions',
    '--disable-background-networking', '--disable-breakpad', `--crash-dumps-dir=${profile}/crashes`, '--disable-component-update', '--disable-sync', '--metrics-recording-only',
    `--remote-debugging-port=${port}`, `--user-data-dir=${profile}`, `--window-size=${width},${height}`, 'about:blank'
  ], { stdio: 'ignore', env: { ...process.env, HOME: profile, XDG_CONFIG_HOME: profile + '/config', XDG_CACHE_HOME: profile + '/cache' } });
  let target;
  for (let i = 0; i < 100; i++) {
    try {
      const list = await (await fetch(`http://127.0.0.1:${port}/json/list`)).json();
      target = list.find(t => t.type === 'page');
      if (target) break;
    } catch { /* not up yet */ }
    await sleep(100);
  }
  if (!target) { chrome.kill(); throw new Error('Chrome did not start'); }
  const ws = new WebSocket(target.webSocketDebuggerUrl);
  await new Promise((ok, bad) => { ws.onopen = ok; ws.onerror = bad; });
  let id = 0;
  const pending = new Map();
  const page = { errors: [], requests: [], logs: [] };
  ws.onmessage = ev => {
    const msg = JSON.parse(ev.data);
    if (msg.id && pending.has(msg.id)) {
      const { ok, bad } = pending.get(msg.id);
      pending.delete(msg.id);
      msg.error ? bad(new Error(msg.error.message)) : ok(msg.result);
    } else if (msg.method === 'Runtime.exceptionThrown') {
      page.errors.push(msg.params.exceptionDetails.exception?.description || msg.params.exceptionDetails.text);
    } else if (msg.method === 'Runtime.consoleAPICalled') {
      const text = msg.params.args.map(a => a.value ?? a.description ?? '').join(' ');
      (msg.params.type === 'error' ? page.errors : page.logs).push(text);
    } else if (msg.method === 'Log.entryAdded' && msg.params.entry.level === 'error') {
      page.errors.push(msg.params.entry.text + ' ' + (msg.params.entry.url || ''));
    } else if (msg.method === 'Network.requestWillBeSent') {
      page.requests.push(msg.params.request.url);
    }
  };
  const send = (method, params = {}) => new Promise((ok, bad) => { pending.set(++id, { ok, bad }); ws.send(JSON.stringify({ id, method, params })); });
  await send('Runtime.enable'); await send('Page.enable'); await send('Network.enable'); await send('Log.enable');
  await send('Emulation.setEmulatedMedia', { features: [{ name: 'prefers-color-scheme', value: dark ? 'dark' : 'light' }] });

  page.send = send;
  page.size = (w, h, mobile = false) => send('Emulation.setDeviceMetricsOverride', { width: w, height: h, deviceScaleFactor: 1, mobile });
  page.goto = url => send('Page.navigate', { url });
  page.eval = async (expr) => {
    const r = await send('Runtime.evaluate', { expression: expr, awaitPromise: true, returnByValue: true });
    if (r.exceptionDetails) throw new Error(r.exceptionDetails.exception?.description || r.exceptionDetails.text);
    return r.result.value;
  };
  page.waitFor = async (expr, ms = 30000) => {
    const t = Date.now();
    while (Date.now() - t < ms) {
      try { if (await page.eval(expr)) return true; } catch { /* page still loading */ }
      await sleep(150);
    }
    throw new Error('Timed out waiting for: ' + expr);
  };
  page.shot = async (file, full = false) => {
    const r = await send('Page.captureScreenshot', { format: 'png', captureBeyondViewport: full });
    writeFileSync(file, Buffer.from(r.data, 'base64'));
  };
  page.click = sel => page.eval(`(() => { const e = document.querySelector(${JSON.stringify(sel)}); if (!e) return false; e.click(); return true; })()`);
  page.key = async key => {
    const code = { ArrowLeft: 37, ArrowRight: 39, Escape: 27, Enter: 13, ArrowDown: 40, ArrowUp: 38, Tab: 9, ' ': 32 }[key];
    const text = key === 'Enter' ? '\r' : key === ' ' ? ' ' : undefined;  // a focused button clicks on Enter/Space only when the key carries text
    await send('Input.dispatchKeyEvent', { type: text ? 'keyDown' : 'rawKeyDown', key, code: key === ' ' ? 'Space' : key, windowsVirtualKeyCode: code, ...(text ? { text } : {}) });
    await send('Input.dispatchKeyEvent', { type: 'keyUp', key, code: key, windowsVirtualKeyCode: code });
  };
  // A real pointer click at the middle of the element (MudSelect opens on pointer events, not on element.click()).
  page.mouse = async sel => {
    const r = await page.eval(`(() => { const e = document.querySelector(${JSON.stringify(sel)}); if (!e) return null; e.scrollIntoView({ block: 'center' }); const b = e.getBoundingClientRect(); return { x: b.left + b.width / 2, y: b.top + b.height / 2 }; })()`);
    if (!r) return false;
    for (const type of ['mousePressed', 'mouseReleased']) await send('Input.dispatchMouseEvent', { type, x: r.x, y: r.y, button: 'left', clickCount: 1 });
    return true;
  };
  // Test-only: change the emulated operating-system colour scheme while the page runs.
  page.os = dark => send('Emulation.setEmulatedMedia', { features: [{ name: 'prefers-color-scheme', value: dark ? 'dark' : 'light' }] });
  page.close = async () => { try { await send('Browser.close'); } catch { /* already gone */ } chrome.kill(); };
  return page;
}

export const sleep = ms => new Promise(r => setTimeout(r, ms));
