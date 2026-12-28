// Opens a built explorer page in a real browser and reports what its script did, as JSON on stdout.
// It asserts nothing: tests/browser/test_explorer_page.py reads the report. Usage: node explorer_check.js <page> <mode>
// The browser is named by REGKG_BROWSER: chromium (default), firefox or webkit.
const playwright = require('playwright');
const engine = playwright[process.env.REGKG_BROWSER || 'chromium'];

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
    out.industries_nav_hidden = await page.evaluate(() => document.getElementById('nav-industries').hidden);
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
    out.frame = await page.evaluate(() => ({ crumbs: [...document.querySelectorAll('#detail .crumbs > :not(.sep)')].map(e => e.tagName + ' ' + e.textContent),
      pager: [...document.querySelectorAll('#detail .pager .card')].map(e => e.className.replace('card ', '') + ' ' + e.querySelector('b').textContent),
      about: document.querySelector('#detail .about').textContent }));
    await page.locator('#detail .pager .card').first().click();
    await page.waitForFunction(h => location.hash !== h, '#s=' + section);
    out.frame.after_step = await page.evaluate(() => decodeURIComponent(location.hash));
    await visit(page, '#s=' + section);
    out.filter_hit = await filter(page, 'quality records');
    out.filter_hit.paragraphs = await page.evaluate(() => [...document.querySelectorAll('#detail .legal p')].map(e => e.textContent));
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
    for (const [name, options] of [['phone', { viewport: { width: 390, height: 844 } }], ['320', { viewport: { width: 320, height: 640 } }],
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
      const listed = () => page.evaluate(() => document.getElementById('list').offsetParent !== null);
      out.widths[name].list_shown = await listed();
      if (!out.widths[name].list_shown) {
        await page.click('#listtoggle');
        out.widths[name].after_toggle = [await listed(), await page.evaluate(() => document.getElementById('listtoggle').getAttribute('aria-expanded'))];
        await page.click('#listtoggle');
        await page.fill('#q', 'a'); await page.waitForTimeout(250);
        out.widths[name].after_typing = await listed();
      }
      out.widths[name].errors = seen.errors;
      await context.close();
    }
  },
  // a part's own view: reached from the overview, from a profile's table and from the part list
  async part(browser, out) {
    const { page, seen } = await open(browser);
    const drawn = mark => page.waitForFunction(m => document.getElementById('detail').textContent.includes(m), mark);
    const now = async () => ({ hash: await page.evaluate(() => location.hash), detail: await text(page, 'detail'), title: await page.title(),
      chosen: await page.evaluate(() => document.getElementById('part').value),
      links: await page.evaluate(() => [...document.querySelectorAll('#detail table button')].map(e => e.textContent)) });
    await visit(page);
    await page.locator('#detail .card.part').first().click();
    await drawn('← All parts');
    out.from_overview = await now();
    await page.locator('#detail table button', { hasText: process.argv[6] }).first().click();
    await page.waitForFunction(() => location.hash.startsWith('#s=') && document.querySelectorAll('#detail [role=tab]').length > 0);
    out.section = { hash: await page.evaluate(() => location.hash) };
    await visit(page, '#i=' + encodeURIComponent(process.argv[4]));
    await drawn('← All industries');
    out.profile = { detail: await text(page, 'detail'),
      rows: await page.evaluate(() => [...document.querySelectorAll('#detail table')][0] ? [...document.querySelectorAll('#detail table')[0].querySelectorAll('tbody tr')].map(r => [...r.cells].map(c => c.textContent)) : []),
      buttons: await page.evaluate(() => [...document.querySelectorAll('#detail table')[0].querySelectorAll('button')].map(e => e.textContent)) };
    await page.locator('#detail table button', { hasText: process.argv[5] }).first().click();
    await drawn('← All parts');
    out.from_profile = await now();
    await page.locator('#detail .chips button').first().click();
    await drawn('← All industries');
    out.back_to_profile = { hash: await page.evaluate(() => location.hash) };
    await page.selectOption('#part', '0');
    await drawn('← All parts');
    out.from_list = await now();
    await page.selectOption('#part', '-1');
    await page.waitForFunction(() => !document.getElementById('detail').textContent.includes('← All parts'));
    out.all_again = await now();
    await visit(page, '#p=' + encodeURIComponent('/no/such/part'));
    out.unknown = await now();
    out.seen = seen;
  },
  // a site of several pages: the home page, a part's page, and the links between them
  async site(browser, out) {
    const { page, seen } = await open(browser);
    const settle = () => page.waitForFunction(() => document.getElementById('listmeta').textContent.length > 0 && document.getElementById('detail').children.length > 0);
    const file = () => page.evaluate(() => location.pathname.split('/').slice(-2).join('/') + location.hash);
    const now = async () => ({ file: await file(), detail: await text(page, 'detail'), title: await page.title(),
      options: await page.evaluate(() => [...document.getElementById('part').options].map(o => o.textContent)),
      list: await page.evaluate(() => [...document.querySelectorAll('#list .sec')].map(e => e.tagName + ' ' + (e.getAttribute('href') || '') + ' ' + e.querySelector('.cite').textContent)),
      gone_offered: await page.evaluate(() => document.getElementById('gone').offsetParent !== null) });
    await visit(page);
    out.home = await now();
    out.home.cards = await page.evaluate(() => [...document.querySelectorAll('#detail .card.part')].map(e => e.tagName + ' ' + e.getAttribute('href')));
    out.home_filter = await filter(page, process.argv[4]);
    out.home_text_filter = await filter(page, process.argv[5]);          // words found only in a section's text
    await page.fill('#q', '');
    await page.waitForTimeout(250);
    await page.locator('#detail a.card.part').nth(1).click();
    await page.waitForURL(/pt901\.html/); await settle();
    out.part = await now();
    out.part_text_filter = await filter(page, process.argv[5]);
    await page.fill('#q', '');
    await page.waitForTimeout(250);
    await page.evaluate(h => { location.hash = h; }, '#s=' + encodeURIComponent(process.argv[6]) + '&t=references');
    await page.waitForFunction(() => document.querySelectorAll('#detail .refs > *').length > 0);
    out.refs = await page.evaluate(() => [...document.querySelectorAll('#detail .refs > *')].map(e => e.tagName + ' ' + e.textContent + ' ' + (e.getAttribute('href') || '')));
    await page.locator('#detail .refs a').first().click();
    await page.waitForURL(/pt900\.html/); await settle();
    out.cited = await now();
    await page.selectOption('#part', { index: 2 });
    await page.waitForURL(/pt901\.html/); await settle();
    out.by_list = { file: await file() };
    await page.click('#nav-industries');
    await page.waitForURL(/index\.html#i=all/); await settle();
    out.industries = { file: await file(), cards: await page.evaluate(() => document.querySelectorAll('#detail .card.ind').length) };
    await page.goBack(); await settle();
    await page.getByRole('link', { name: '← All parts' }).click();
    await page.waitForURL(/index\.html$/); await settle();
    out.back_home = { file: await file() };
    out.seen = seen;
  },
  // the Industries view of a page built with the catalog
  async industries(browser, out) {
    const { page, seen } = await open(browser);
    const cards = () => page.evaluate(() => [...document.querySelectorAll('#detail .card.ind .t span:first-child')].map(e => e.textContent));
    const pressed = () => page.evaluate(() => [...document.querySelectorAll('#detail .filters [aria-pressed=true]')].map(e => e.textContent));
    await visit(page, '#i=all');
    out.nav_hidden = await page.evaluate(() => document.getElementById('nav-industries').hidden);
    out.index = { detail: await text(page, 'detail'), cards: await cards(), pressed: await pressed() };
    await page.getByRole('button', { name: 'With a held part', exact: true }).click();
    out.held_only = { cards: await cards(), pressed: await pressed() };
    await page.getByRole('button', { name: 'All', exact: true }).click();
    await page.fill('#q', process.argv[5]);
    await page.waitForTimeout(250);
    out.filtered = { cards: await cards() };
    await page.fill('#q', 'zzzz no such words');
    await page.waitForTimeout(250);
    out.no_match = { cards: await cards(), detail: await text(page, 'detail') };
    await page.fill('#q', '');
    await page.waitForTimeout(250);
    await page.locator('#detail .card.ind', { hasText: process.argv[6] }).first().click();
    await page.waitForFunction(() => document.getElementById('detail').textContent.includes('← All industries'));   // the page has drawn it
    out.profile = { hash: await page.evaluate(() => location.hash), detail: await text(page, 'detail'),
      tables: await page.evaluate(() => document.querySelectorAll('#detail table').length) };
    await page.getByRole('button', { name: '← All industries' }).click();
    await page.waitForFunction(() => document.querySelectorAll('#detail .card.ind').length > 0);
    out.back = { cards: (await cards()).length };
    await visit(page, '#i=' + encodeURIComponent('no-such-industry'));
    out.unknown = { cards: (await cards()).length };
    await page.click('#nav-sections');
    await page.waitForTimeout(150);
    out.sections_again = { hash: await page.evaluate(() => location.hash), cards: (await cards()).length,
      cites: await page.evaluate(() => document.querySelectorAll('#list .cite').length) };
    out.seen = seen;
  },
  // the keyboard: "/" to the filter, arrows through the list, Enter to open, a tab by key
  async keyboard(browser, out) {
    const { page, seen } = await open(browser);
    const where = () => page.evaluate(() => { const a = document.activeElement;
      return { id: a.id || null, sec: a.classList.contains('sec'), cite: a.querySelector && a.querySelector('.cite') ? a.querySelector('.cite').textContent : null }; });
    await visit(page);
    out.cites = await page.evaluate(() => [...document.querySelectorAll('#list .sec .cite')].map(e => e.textContent));
    out.steps = [];
    for (const key of ['/', 'ArrowDown', 'ArrowDown', 'ArrowUp', 'ArrowUp']) { await page.keyboard.press(key); out.steps.push([key, await where()]); }
    await page.keyboard.type('a/b');                             // a slash typed into the box is a character
    out.typed = await page.evaluate(() => document.getElementById('q').value);
    await page.fill('#q', process.argv[4]);
    await page.waitForTimeout(250);
    out.filtered_cites = await page.evaluate(() => [...document.querySelectorAll('#list .sec .cite')].map(e => e.textContent));
    await page.keyboard.press('Enter');
    await page.waitForFunction(() => location.hash.includes('s=') && document.querySelectorAll('#detail [role=tab]').length > 0);
    out.opened = { hash: await page.evaluate(() => decodeURIComponent(location.hash)), detail: (await text(page, 'detail')).slice(0, 120) };
    await page.locator('[role=tab]', { hasText: 'Timeline' }).focus();
    await page.keyboard.press('Enter');
    await page.waitForFunction(() => { const on = document.querySelector('[role=tab][aria-selected=true]'); return on && /timeline/i.test(on.textContent); });
    out.tab_by_key = await page.evaluate(() => [...document.querySelectorAll('[role=tab][aria-selected=true]')].map(e => e.textContent));
    out.seen = seen;
  },
  // print: the controls go, the text and the standing notice stay
  async print(browser, out) {
    const { page, seen } = await open(browser);
    await visit(page, '#s=' + encodeURIComponent(process.argv[4]));
    const shown = () => page.evaluate(() => { const on = s => { const e = document.querySelector(s); return !!e && getComputedStyle(e).display !== 'none'; };
      return { search: on('.top .search'), theme: on('#theme'), list: on('aside'), tabs: on('.tabs'), notice: on('.notice'), detail: on('#detail') }; });
    out.screen = await shown();
    await page.emulateMedia({ media: 'print' });
    out.print = await shown();
    out.print_text = await page.evaluate(() => [document.getElementById('notice').textContent, document.getElementById('detail').textContent.slice(0, 400)]);
    out.seen = seen;
  },
};

(async () => {
  const browser = await engine.launch();
  const out = {};
  try { await modes[mode](browser, out); } finally { await browser.close(); }
  process.stdout.write(JSON.stringify(out));
})().catch(error => { console.error(String(error && error.stack || error)); process.exit(1); });
