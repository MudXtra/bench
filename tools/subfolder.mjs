// The site must run from any folder: serve the parent folder and open /site/ (no index.html in the address).
import { spawn } from 'node:child_process';
import { launch, sleep } from './cdp.mjs';
const here = new URL('..', import.meta.url).pathname;
const server = spawn('python3', ['-I', '-m', 'http.server', '8473', '--bind', '127.0.0.1', '--directory', here], { stdio: 'ignore' });
await sleep(1200);
const page = await launch({ profile: here + '.chrome-profile' });
let ok = false;
try {
  await page.size(1280, 800);
  await page.goto('http://127.0.0.1:8473/site/#m=hy4');
  await page.waitFor(`document.querySelectorAll('.model-dlg').length > 0`, 60000);
  await sleep(800);
  const name = await page.eval(`document.querySelector('#d-name').textContent.trim()`);
  const cards = await page.eval(`document.querySelectorAll('.mcard').length`);
  const img = await page.eval(`(() => { const i = document.querySelector('.th img'); return i.complete && i.naturalWidth > 0 ? new URL(i.src).pathname : 'not loaded'; })()`);
  ok = name === 'Hy4-flash IQ3' && cards === 15 && img.startsWith('/site/showcase/') && page.errors.length === 0;
  console.log(JSON.stringify({ ok, name, cards, img, errors: page.errors }));
} finally { await page.close(); server.kill(); }
process.exit(ok ? 0 : 1);
