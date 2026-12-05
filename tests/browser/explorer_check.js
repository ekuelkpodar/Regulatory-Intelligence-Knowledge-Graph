// Opens a built explorer page in a real browser and reports what its script did, as JSON on stdout.
// It asserts nothing: tests/browser/test_explorer_page.py reads the report. Usage: node explorer_check.js <page> <mode>
const { chromium, devices } = require('playwright');

const page_path = process.argv[2], mode = process.argv[3];
const base = 'file://' + page_path;

async function open(browser, options) {
  const context = await browser.newContext(options || { viewport: { width: 1280, height: 800 } });
  const page = await context.newPage();
  const seen = { errors: [], console_errors: [], requests: [], dialogs: 0 };
  page.on('pageerror', e => seen.errors.push(String(e)));
  page.on('console', m => { if (m.type() === 'error') seen.console_errors.push(m.text()); });
  page.on('request', r => { if (r.url().split('#')[0] !== base) seen.requests.push(r.url()); });
  page.on('dialog', d => { seen.dialogs++; d.dismiss(); });
  return { context, page, seen };
}
async function visit(page, hash) {
  await page.goto('about:blank');
  await page.goto(base + (hash || ''));
  await page.waitForFunction(() => document.getElementById('listmeta').textContent.length > 0);
}
const text = (page, id) => page.evaluate(i => document.getElementById(i).textContent, id);
async function filter(page, q) {
  await page.fill('#q', q);
  await page.waitForTimeout(250);                      // the page waits 120 ms after the last key
  return page.evaluate(() => ({
    meta: document.getElementById('listmeta').textContent,
    cites: [...document.querySelectorAll('#list .cite')].map(e => e.textContent),
    marks: [...new Set([...document.querySelectorAll('mark')].map(m => m.textContent))] }));
}

const modes = {
  // a page over the synthetic pilot corpus: routing, tabs, theme, standing statements
  async pilot(browser, out) {
    const { page, seen } = await open(browser);
    await visit(page);
    out.title = await page.title();
    out.notice = await text(page, 'notice');
    out.overview = await filter(page, '');
    const section = encodeURIComponent(process.argv[4]);
    out.tabs = {};
    for (const tab of ['text', 'changes', 'timeline', 'references', 'assertions', 'log']) {
      await visit(page, '#s=' + section + '&t=' + tab);
      out.tabs[tab] = { detail: await text(page, 'detail'),
        selected: await page.evaluate(() => [...document.querySelectorAll('[role=tab][aria-selected=true]')].map(e => e.textContent)) };
    }
    await visit(page, '#s=' + section);
    out.filter_hit = await filter(page, 'quality records');
    out.filter_miss = await filter(page, 'zzzz no such words');
    await page.keyboard.press('Escape');
    await page.waitForTimeout(250);
    out.after_escape = await filter(page, '');
    await page.click('#theme');
    out.theme_after_click = await page.evaluate(() => [document.documentElement.getAttribute('data-theme'), document.getElementById('theme').textContent]);
    await visit(page, '#s=' + encodeURIComponent('/no/such/section'));
    out.unknown_section_detail = (await text(page, 'detail')).slice(0, 200);
    out.seen = seen;
  },
  // a page whose text has script marks and markup-looking characters
  async scripts(browser, out) {
    const { page, seen } = await open(browser);
    await visit(page, '#s=' + encodeURIComponent(process.argv[4]));
    out.detail = await text(page, 'detail');
    out.injected = await page.evaluate(() => ({ flag: window.__regkg_hit === undefined ? null : window.__regkg_hit,
      elements: document.querySelectorAll('#detail img, #detail script, #detail iframe, #list img, #list script').length }));
    out.filters = {};
    for (const q of JSON.parse(process.argv[5])) out.filters[q] = await filter(page, q);
    out.seen = seen;
  },
  // the header at several widths: nothing outside the window, no sideways scroll
  async layout(browser, out) {
    out.widths = {};
    const section = '#s=' + encodeURIComponent(process.argv[4]);
    for (const [name, options] of [['phone', devices['iPhone 13']], ['320', { viewport: { width: 320, height: 640 } }],
                                   ['800', { viewport: { width: 800, height: 900 } }], ['1280', { viewport: { width: 1280, height: 800 } }]]) {
      const { context, page, seen } = await open(browser, options);
      await visit(page, section);
      out.widths[name] = await page.evaluate(() => {
        const width = document.documentElement.clientWidth, box = e => e.getBoundingClientRect();
        const outside = [...document.querySelectorAll('.top *')].filter(e => box(e).width && (box(e).right > width + 1 || box(e).left < -1));
        const search = box(document.querySelector('.search')), brand = box(document.querySelector('.brand'));
        return { width, scroll_width: document.documentElement.scrollWidth, outside: outside.length,
                 search_width: Math.round(search.width), search_below_brand: search.top >= brand.bottom - 1 };
      });
      out.widths[name].errors = seen.errors;
      await context.close();
    }
  },
};

(async () => {
  const browser = await chromium.launch();
  const out = {};
  try { await modes[mode](browser, out); } finally { await browser.close(); }
  process.stdout.write(JSON.stringify(out));
})().catch(error => { console.error(String(error && error.stack || error)); process.exit(1); });
