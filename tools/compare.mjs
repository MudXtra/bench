// Screenshots of the source page and the built site at the same scroll positions, for a side-by-side look.
import { launch, sleep } from './cdp.mjs';
import { mkdirSync } from 'node:fs';
const here = new URL('..', import.meta.url).pathname;
const out = here + 'shots/compare/';
mkdirSync(out, { recursive: true });
const sites = { source: 'http://127.0.0.1:8472/source-fable.html', mud: 'http://127.0.0.1:8471/index.html' };
const page = await launch({ profile: here + '.chrome-profile' });
try {
  for (const [name, url] of Object.entries(sites)) {
    for (const [label, w, h, mobile] of [['desktop', 1440, 900, false], ['phone', 390, 844, true]]) {
      await page.size(w, h, mobile);
      await page.goto('about:blank'); await sleep(200);
      await page.goto(url);
      await page.waitFor(`document.querySelectorAll('.rows a, .rows .row').length > 0`, 60000);
      await sleep(2400);
      await page.shot(`${out}${label}-1-top-${name}.png`);
      for (const [i, id] of [[2, 'grades'], [3, 'models']]) {
        await page.eval(`document.getElementById('${id}').scrollIntoView()`);
        await sleep(500);
        await page.shot(`${out}${label}-${i}-${id}-${name}.png`);
      }
      await page.eval(`window.scrollTo(0, document.getElementById('models').offsetTop + ${mobile ? 500 : 330})`);
      await sleep(500);
      await page.shot(`${out}${label}-4-cards-${name}.png`);
    }
  }
} finally { await page.close(); }
