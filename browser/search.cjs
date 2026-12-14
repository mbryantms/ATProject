// Run against the isolated ResearchSearchTests corpus. Never send queries to production.
const assert = require('node:assert/strict');
const { chromium } = require('playwright');
const { origin, hostname } = new URL(
  process.env.SEARCH_TEST_URL || 'http://127.0.0.1:8765',
);
assert.ok(['127.0.0.1', 'localhost', '[::1]'].includes(hostname));
const search = origin + '/search/';
async function checkSearchFocus(input) {
  const styles = await input.evaluate((el) => {
    const rule = getComputedStyle(el.closest('.find-field'), '::after');
    return [
      getComputedStyle(el).outlineStyle,
      rule.borderBottomStyle,
      rule.borderBottomWidth,
    ];
  });
  assert.deepEqual(styles, ['none', 'solid', '3px']);
}
async function run(browser) {
  const errors = [];
  async function page(options = {}) {
    const p = await browser.newPage({
      viewport: { width: 375, height: 760 },
      reducedMotion: 'reduce',
      ...options,
    });
    p.setDefaultTimeout(5000);
    p.on('pageerror', (e) => errors.push(e.message));
    await p.route('**/*', (r) =>
      new URL(r.request().url()).origin === origin ? r.continue() : r.abort(),
    );
    return p;
  }
  const p = await page({ hasTouch: true });
  await p.goto(search + '?q=Vaswani');
  const input = p.locator('[data-search-page-input]');
  const results = p.locator('[data-search-page] .find-title');
  const trigger = p.locator('[data-search-trigger]');
  const dialog = p.locator('.find-dialog');
  const box = dialog.locator('input');
  for (const w of [320, 375, 952, 1440, 1847]) {
    await p.setViewportSize({ width: w, height: 760 });
    await p.evaluate(() => document.fonts.ready);
    assert.ok(
      await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth),
    );
    assert.equal(
      await p.evaluate(
        () =>
          new Set(
            [...document.querySelectorAll('.find-tabs a')].map((el) => el.offsetTop),
          ).size,
      ),
      1,
    );
    await input.focus();
    await checkSearchFocus(input);
    await p.locator('.find-filters summary').click();
    const panel = p.locator('.find-filters .find-drawer');
    const sheet = await p.evaluate(() => !matchMedia('(min-width:82rem)').matches);
    if (sheet) await p.locator('.find-sheet[open]').waitFor();
    await panel.waitFor();
    const bounds = await panel.boundingBox();
    assert.ok(
      bounds.x >= 0 && bounds.x + bounds.width <= w + 1,
      JSON.stringify(bounds),
    );
    for (const field of ['categories', 'completion', 'source_year', 'venue']) {
      const control = panel.locator('[name="' + field + '"]');
      await control.focus();
      const ring = await control.evaluate((el) => {
        const style = getComputedStyle(el);
        return [style.outlineStyle, style.outlineWidth, style.outlineOffset];
      });
      assert.deepEqual(ring, ['solid', '2px', '-2px']);
    }
    if (sheet) await p.keyboard.press('Escape');
    else await p.locator('.find-filters summary').click();
    await p.locator('.find-filters[open]').waitFor({ state: 'detached' });
  }
  console.log('Widths and filter panels passed');
  await p.setViewportSize({ width: 375, height: 760 });
  for (const [theme, scheme] of [
    ['light', 'dark'],
    ['dark', 'dark'],
    ['auto', 'dark'],
    ['light', 'light'],
    ['dark', 'light'],
    ['auto', 'light'],
  ]) {
    await p.emulateMedia({ colorScheme: scheme });
    await p.locator('[data-theme-toggle]').first().click();
    assert.equal(await p.evaluate(() => document.documentElement.dataset.theme), theme);
    await trigger.focus();
    await p.keyboard.press('Control+k');
    await box.fill('Vaswani');
    await dialog.locator('.find-title').first().waitFor();
    assert.ok(await box.evaluate((b) => document.activeElement === b));
    await checkSearchFocus(box);
    const bg = await dialog.evaluate((d) => getComputedStyle(d).backgroundColor);
    const dark = (theme === 'auto' ? scheme : theme) === 'dark';
    assert.equal(parseInt(bg.match(/\d+/)[0], 10) < 128, dark, bg);
    await p.keyboard.press('ArrowDown');
    assert.match(await dialog.locator('.find-selected').innerText(), /Attention/);
    await p.keyboard.press('Escape');
    await p.waitForFunction(() =>
      document.activeElement.matches('[data-search-trigger]'),
    );
  }
  console.log('Themes, focus, Escape and selection passed');
  await trigger.click();
  await dialog.locator('.find-title').first().waitFor();
  await p.keyboard.press('ArrowDown');
  await p.keyboard.press('Enter');
  await p.waitForURL('**/library/source/vaswani2023attention/');
  await p.locator('a[href$="#cite-occurrence-2"]').first().click();
  await p.locator('#cite-occurrence-2').waitFor();
  await p.goto(search + '?q=Vaswani');
  await p.locator('.find-passage').first().click();
  await p.waitForURL((url) => url.hash === '#figure-references');
  const navigator = p.locator('.search-highlight-banner');
  await navigator.waitFor();
  assert.equal(await navigator.locator('mark').textContent(), 'Vaswani');
  assert.match(await navigator.getByRole('status').innerText(), /^\d+ of \d+$/);
  assert.ok(await p.locator('mark.find-current').count());
  await p.locator('[aria-label="Next match"]').click();
  await p.locator('[aria-label="Clear highlights"]').click();
  assert.ok(!p.url().includes('highlight='));
  await p.goBack();
  await p.locator('.find-passage').waitFor();
  assert.equal(await input.inputValue(), 'Vaswani');
  console.log('Library, occurrences, passage, highlights and Back passed');
  await p.locator('.find-filters summary').click();
  await p.locator('[name=year]').fill('2001');
  await p.locator('.find-actions button').click();
  await p.locator('.find-active').waitFor();
  assert.equal(await results.count(), 1);
  await p.goBack();
  await results.nth(1).waitFor();
  await p.goto(search + '?q=lorem&scope=articles&limit=1&sort=date-oldest');
  await p.locator('.find-pager a').last().click();
  await p.locator('.find-count').filter({ hasText: '2–2' }).waitFor();
  await input.fill('markup');
  await p.locator('.find-count').filter({ hasText: '1–1' }).waitFor();
  assert.match(p.url(), /sort=date-oldest/);
  assert.ok(!p.url().includes('offset='));
  await p.route('**/search/**', async (r) => {
    const q = new URL(r.request().url()).searchParams.get('q');
    if (q === 'late') {
      await new Promise((resolve) => setTimeout(resolve, 650));
      await r.fulfill({ body: 'Late result' });
    } else if (q === 'blocked') await r.fulfill({ status: 429 });
    else await r.continue();
  });
  const pending = p.waitForRequest((r) => r.url().includes('q=late'));
  await input.fill('late');
  await pending;
  await input.fill('Vaswani');
  await results.first().waitFor();
  await p.waitForTimeout(700);
  assert.match(await results.first().innerText(), /Citations/);
  await input.fill('blocked');
  await p.locator('.find-error button').waitFor();
  await input.fill('');
  await p.locator('[data-search-page] .find-tips:visible').waitFor();
  assert.equal(await results.count(), 0);
  assert.ok(!p.url().includes('q='));
  console.log('Filtering, pagination, late responses, rate limits and clear passed');
  const basic = await page({ javaScriptEnabled: false });
  await basic.goto(search);
  await basic.locator('[data-search-page-input]').fill('Vaswani');
  await basic.locator('.find-field button').click();
  await basic.locator('.find-passage').waitFor();
  assert.equal(await basic.locator('.find-title').count(), 2);
  await basic.goto(origin + '/library/');
  await basic.evaluate(() => document.fonts.ready);
  const key = basic.locator('.library-key').first();
  for (const width of [320, 1040]) {
    await basic.setViewportSize({ width, height: 760 });
    await key.evaluate((code) => {
      const link = code.closest('a');
      const prefix = document.createElement('span');
      prefix.style.display = 'inline-block';
      prefix.style.width = '95%';
      prefix.textContent = 'Reference.';
      link.parentElement.replaceChildren(prefix, ' ', link);
      code.textContent = '@okonkwo2023emergent';
    });
    const lines = await key.evaluate((code) => {
      const range = document.createRange();
      range.selectNodeContents(code);
      return range.getClientRects().length;
    });
    assert.equal(lines, 1, 'Move a citation key intact to the next line');
    assert.ok(
      await key.evaluate((code) => {
        code.textContent = '@' + 'x'.repeat(120);
        const entry = code.closest('.library-entry');
        return entry.scrollWidth <= entry.clientWidth + 1;
      }),
      'Oversized keys must stay within the reference',
    );
  }
  console.log('Library citation key wrapping passed');
  const article = await page({ hasTouch: true });
  const longTerm = 'Dépôt Légal and accented characters';
  const query = new URLSearchParams({ highlight: longTerm });
  query.append('highlight', 'Inline');
  await article.goto(origin + '/posts/lorem-ipsum-inline-markup/?' + query);
  const bar = article.locator('.search-highlight-banner');
  assert.equal(await bar.locator('mark').textContent(), longTerm + ' · Inline');
  for (const width of [320, 375, 1024, 1440]) {
    await article.setViewportSize({ width, height: 760 });
    const bounds = await bar.boundingBox();
    assert.ok(Math.abs(bounds.x + bounds.width / 2 - width / 2) < 1);
    assert.ok(bounds.x >= 0);
    assert.ok(await bar.evaluate((el) => el.scrollWidth <= el.clientWidth));
    for (const button of await bar.getByRole('button').all()) {
      const box = await button.boundingBox();
      const icon = await button.locator('svg').boundingBox();
      assert.ok(box.width >= 44 && box.height >= 44);
      for (const [axis, size] of [
        ['x', 'width'],
        ['y', 'height'],
      ]) {
        const center = (rect) => rect[axis] + rect[size] / 2;
        assert.ok(Math.abs(center(icon) - center(box)) < 1);
      }
    }
  }
  const count = bar.getByRole('status');
  const initialCount = await count.innerText();
  await bar.getByLabel('Next match').tap();
  assert.notEqual(await count.innerText(), initialCount);
  await bar.getByLabel('Previous match').tap();
  assert.equal(await count.innerText(), initialCount);
  await bar.getByLabel('Clear highlights').tap();
  assert.equal(await article.locator('mark.search-highlight').count(), 0);
  console.log('Search terms, centered controls and touch navigation passed');
  assert.deepEqual(errors, []);
  console.log('Native GET search passed');
}
(async () => {
  const b = await chromium.launch({ executablePath: process.env.CHROMIUM });
  try {
    await run(b);
  } finally {
    await b.close();
  }
})();
