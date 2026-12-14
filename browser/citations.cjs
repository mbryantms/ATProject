// Run after npm run build, with Playwright installed. An optional HTML
// argument substitutes a complete Django-rendered page for the small fixture.
const { chromium } = require('playwright');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const html = process.argv[2]
  ? fs.readFileSync(process.argv[2], 'utf8')
  : `<!doctype html>
<meta name="viewport" content="width=device-width">
<link rel="stylesheet" href="/static/css/dist/base.css">
<link rel="stylesheet" href="/static/css/dist/bibliography.css">
<script defer src="/static/js/dist/main.js"></script>
<script defer src="/static/js/dist/citation-tooltip.js"></script>
<button data-theme-toggle>Theme</button>
<p style="margin-top:45vh"><a class="citation" href="#ref-one" data-citation-keys="one two">Smith and Taylor</a></p>
<div style="margin-top:130vh" id="ref-one"><span class="reference-text">City Survey Records <a href="#source">Source</a></span></div>
<div id="ref-two"><span class="reference-text">Second reference ${'X'.repeat(130)}</span></div>`;
// Exercise the different block widths that can trigger mobile text inflation.
async function checkArticleType(page) {
  const result = await page.locator('#markdownBody').evaluate((body) => {
    const sample = document.createElement('section');
    sample.className = 'block level2';
    sample.innerHTML = `<p>Sample</p><div class="sans-serif"><p>Sample</p></div>
      <blockquote><p>Quote</p><blockquote><p>Nested quote</p></blockquote></blockquote>`;
    body.append(sample);
    const [serif, sans, quote, nested] = sample.querySelectorAll('p');
    const size = (el) => parseFloat(getComputedStyle(el).fontSize);
    const widths = Array.from(
      sample.children,
      (el) => el.getBoundingClientRect().width,
    );
    // Older cached articles can still contain a drop cap inside a margin note.
    const opening = document.createElement('p');
    opening.className = 'dropcap dropcap-cinzel';
    const placement = innerWidth >= 1497 ? 'sidenote' : 'inline';
    opening.innerHTML = `<span class="marginnote ${placement}"><span class="marginnote-inner-wrapper"><span class="dropcap-letter"><span class="dropcap-punct">“</span>M</span>argin note”</span></span><span class="dropcap-letter">B</span>ody.`;
    sample.append(opening);
    const note = opening.querySelector('.marginnote-inner-wrapper');
    const letter = note.querySelector('.dropcap-letter');
    const values = {
      noteSize: size(note),
      letterSize: size(letter),
      quoteSize: size(letter.firstElementChild),
      letterStyle: getComputedStyle(letter).fontStyle,
      noteStyle: getComputedStyle(note).fontStyle,
      letterFloat: getComputedStyle(letter).float,
      bodyCap: size(opening.lastElementChild),
      adjust: getComputedStyle(quote).textSizeAdjust,
      body: size(body),
      serif: size(serif),
      sans: size(sans),
      quote: size(quote),
      nested: size(nested),
      widths,
    };
    sample.remove();
    return values;
  });
  assert.equal(result.adjust, '100%');
  assert.equal(result.letterSize, result.noteSize);
  assert.equal(result.quoteSize, result.noteSize);
  assert.equal(result.letterStyle, result.noteStyle);
  assert.equal(result.letterFloat, 'none');
  assert.ok(result.bodyCap > result.serif);
  assert.equal(result.serif, result.body);
  assert.equal(result.sans, result.serif);
  assert.ok(Math.abs(result.quote - 0.95 * result.serif) < 0.1);
  assert.equal(result.nested, result.quote);
  assert.ok(Math.max(...result.widths) - Math.min(...result.widths) < 1);
}

// A wheel over a wide table should pan its columns but never trap the page.
async function checkTableScroll(page) {
  const start = await page.evaluate(() => {
    const block = document.createElement('div');
    block.id = 'scroll-test';
    block.className = 'table-wrapper width-full';
    block.innerHTML =
      '<div class="table-scroll-wrapper"><table style="min-width:200vw"><tbody><tr><td style="height:160px">Wide table</td></tr></tbody></table></div>';
    const body = document.querySelector('#markdownBody');
    const y = scrollY;
    body.prepend(block);
    block.scrollIntoView({ block: 'center', behavior: 'instant' });
    return y;
  });
  const table = page.locator('#scroll-test .table-scroll-wrapper');
  const position = await table.boundingBox();
  await page.mouse.move(position.x + position.width / 2, position.y + 75);
  await page.mouse.wheel(160, 0);
  await page.waitForFunction(
    () => document.querySelector('#scroll-test .table-scroll-wrapper').scrollLeft > 0,
  );
  const y = await page.evaluate(() => scrollY);
  await page.mouse.wheel(0, 50);
  await page.waitForFunction((before) => scrollY > before, y);
  await page.mouse.wheel(0, -50);
  await page.waitForFunction((before) => scrollY <= before, y);
  // Tall tables keep their own vertical scroll until the last row.
  await table.evaluate((el) => {
    el.querySelector('td').style.height = '1200.375px';
    el.scrollTop = el.scrollHeight;
  });
  await table.hover();
  const lastRow = await page.evaluate(() => scrollY);
  await page.mouse.wheel(0, 60);
  await page.waitForFunction((before) => scrollY > before, lastRow);
  await page.evaluate((initial) => {
    document.querySelector('#scroll-test').remove();
    window.scrollTo({ top: initial, behavior: 'instant' });
  }, start);
}

// The left gutter can also contain a margin note on wide displays.
async function checkOpeningClearance(page) {
  const result = await page.locator('.article-opening').evaluate((opening) => {
    const root = document.documentElement;
    const originalClasses = root.className;
    const paragraph = document.createElement('p');
    paragraph.className = 'has-margin-note';
    paragraph.innerHTML = '<span class="marginnote sidenote">A note</span>Opening text';
    const wide = document.createElement('div');
    wide.className = 'width-full';
    opening.after(paragraph, wide);
    root.classList.remove('reader-wide');
    root.classList.add('reader-narrow');
    const outline = opening.querySelector('nav').getBoundingClientRect();
    const note = paragraph.firstChild.getBoundingClientRect();
    const table = wide.getBoundingClientRect();
    paragraph.remove();
    wide.remove();
    root.className = originalClasses;
    return {
      noteClear: note.width > 0 && note.right <= outline.left,
      wideClear: table.top >= outline.bottom,
    };
  });
  assert.ok(result.noteClear, 'Margin notes must stay clear of the open outline');
  assert.ok(result.wideClear, 'Full-width blocks must clear the open outline');
}

// Move a full-width block through the navigator in both directions.
async function checkNavigatorClearance(page, widget) {
  const box = await widget.boundingBox();
  const start = await page.evaluate(
    (initialTop) => {
      const block = document.createElement('div');
      block.id = 'clearance-test';
      block.className = 'width-full';
      block.style.cssText = 'position:absolute; height:48px; left:0; top:0; width:100%';
      const body = document.querySelector('#markdownBody');
      body.append(block);
      block.style.top = initialTop - block.getBoundingClientRect().top + 'px';
      return scrollY;
    },
    box.y + box.height + 40,
  );
  const block = page.locator('#clearance-test');
  const place = async (y, visible) => {
    await block.evaluate(async (el, top) => {
      window.scrollBy(0, el.getBoundingClientRect().top - top);
      for (let i = 0; i < 3; i++) {
        await new Promise(requestAnimationFrame);
      }
    }, y);
    assert.equal(await widget.isVisible(), visible, 'Navigator at block top ' + y);
  };
  const below = box.y + box.height;
  const above = box.y - 48;
  await place(below + 32, true);
  await widget.locator('button').click();
  await widget.locator('#section-outline').waitFor({ state: 'visible' });
  await page.keyboard.press('Escape');
  await place(below + 4, false);
  await place(below + 11, false);
  await place(below + 20, true);
  await place(box.y + 20, false);
  await place(above - 20, true);
  await place(above - 4, false);
  await place(below + 32, true);
  await place(box.y + 20, false);
  await block.evaluate((el, y) => {
    el.remove();
    window.scrollTo(0, y);
  }, start);
  await widget.waitFor({ state: 'visible' });
}

// Use the actual stylesheet, including generated brand, category and file rules.
async function checkLinkIcons(page, dark) {
  const icons = await page.evaluate(() => {
    const sample = document.createElement('div');
    document.body.append(sample);
    const values = ['youtube', 'doi', 'newspaper', 'pdf'].map((name) => {
      const link = document.createElement(name === 'newspaper' ? 'span' : 'a');
      if (name === 'newspaper') link.className = 'icon-specimen';
      link.dataset.linkIcon = name;
      link.dataset.linkIconType = 'svg';
      link.textContent = 'Source';
      sample.append(link);
      const style = getComputedStyle(link, '::after');
      return { name, url: style.backgroundImage, filter: style.filter };
    });
    sample.remove();
    return values;
  });
  for (const icon of icons) {
    assert.ok(icon.url.startsWith('url("http://testserver/static/'), icon.url);
    assert.ok(icon.url.endsWith('/' + icon.name + '.svg")'), icon.name);
    assert.equal(icon.filter, dark ? 'invert(1)' : 'none');
  }
}

async function run() {
  const browser = await chromium.launch({ executablePath: process.env.CHROMIUM });
  try {
    for (const width of [320, 375, 376, 390, 768, 900, 1024, 1440, 1761]) {
      const touch = width < 500;
      const p = await browser.newPage({
        viewport: { width, height: 780 },
        hasTouch: touch,
        reducedMotion: 'reduce',
      });
      p.setDefaultTimeout(3500);
      const errors = [];
      p.on('pageerror', (err) => errors.push(err.message));
      await p.route('**/*', (r) => {
        const url = new URL(r.request().url());
        if (url.host !== 'testserver') return r.abort();
        if (!url.pathname.startsWith('/static/'))
          return r.fulfill({ contentType: 'text/html', body: html });
        const path = '.' + url.pathname;
        return fs.existsSync(path) ? r.fulfill({ path }) : r.abort();
      });
      await p.goto('http://testserver/posts/fixture/');
      await p.evaluate(() => document.fonts.ready);
      const link = p.locator('a.citation').first();
      assert.equal(await p.locator('button.citation-preview').count(), 0);
      const jump = p.locator('.citation-tooltip .citation-bibliography').first();
      const tip = p.locator('.citation-tooltip');
      if (process.argv[2]) {
        await p.screenshot({ path: 'article-' + width + '.png' });
        const history = p.locator('.page-date-range .publication-history');
        assert.ok(await history.isVisible());
        const dates = p.locator('.page-date-range .tooltip-trigger').first();
        assert.equal(await dates.locator('a').count(), 0);
        assert.notEqual(
          await dates.getAttribute('aria-describedby'),
          await history.getAttribute('aria-describedby'),
        );
        assert.ok(await p.locator('.history-divider').isVisible());
        assert.equal(
          await history.locator('svg').evaluate((el) => getComputedStyle(el).fill),
          'none',
        );
        assert.equal(await p.locator('.article-ratings svg').count(), 2);
        assert.ok(
          await p
            .locator('.article-ratings')
            .evaluate((el) => el.scrollWidth <= el.clientWidth + 1),
        );
        for (const selector of [
          '.page-date-range',
          '.page-status',
          '.reading-time',
          '.page-bibliography',
          '.article-ratings',
        ]) {
          const triggers = await p.locator(selector + ' .tooltip-trigger').all();
          assert.equal(
            triggers.length,
            ['.article-ratings', '.page-date-range'].includes(selector) ? 2 : 1,
          );
          for (const trigger of triggers) {
            const id = await trigger.getAttribute('data-tooltip-target');
            const tooltip = p.locator('#' + id);
            const target = p.locator('[aria-describedby="' + id + '"]');
            await target.focus();
            await tooltip.waitFor({ state: 'visible' });
            await p.locator('#' + id + '[data-popper-placement]').waitFor();
            const bounds = await tooltip.boundingBox();
            assert.ok(
              bounds.x >= 0 && bounds.x + bounds.width <= width + 1,
              JSON.stringify({ width, selector, bounds }),
            );
            await p.keyboard.press('Escape');
            await tooltip.waitFor({ state: 'hidden' });
            if (!touch) {
              await trigger.hover();
              await tooltip.waitFor({ state: 'visible' });
              await p.keyboard.press('Escape');
            }
          }
        }
        const positions = await p
          .locator('.page-metadata-fields > span')
          .evaluateAll((nodes) =>
            nodes.map((node) => Math.round(node.getBoundingClientRect().top)),
          );
        assert.ok(
          Math.max(...positions) - Math.min(...positions) < 6,
          JSON.stringify({ width, positions }),
        );
      }
      for (const theme of ['light', 'dark', 'auto']) {
        await p.locator('[data-theme-toggle]').first().click();
        assert.equal(
          await p.evaluate(() => document.documentElement.dataset.theme),
          theme,
        );
        await link.evaluate((e) =>
          e.scrollIntoView({ block: 'center', behavior: 'instant' }),
        );
        if (touch) await link.tap();
        else await link.hover();
        await tip.waitFor({ state: 'visible' });
        assert.equal(new URL(p.url()).hash, '');
        assert.equal(await link.getAttribute('aria-expanded'), 'true');
        assert.equal(await jump.getAttribute('href'), await link.getAttribute('href'));
        if (!process.argv[2]) {
          assert.deepEqual(
            await tip
              .locator('.citation-bibliography')
              .evaluateAll((nodes) => nodes.map((n) => n.hash)),
            ['#ref-one', '#ref-two'],
          );
        }
        for (const scheme of ['light', 'dark']) {
          await p.emulateMedia({ colorScheme: scheme });
          await p.evaluate(
            () =>
              new Promise((resolve) =>
                requestAnimationFrame(() => requestAnimationFrame(resolve)),
              ),
          );
          const dark = theme === 'dark' || (theme === 'auto' && scheme === 'dark');
          if (width === 375 || width === 1440) await checkLinkIcons(p, dark);
          const style = await tip.evaluate((e) => {
            const s = getComputedStyle(e),
              rect = e.getBoundingClientRect();
            return {
              bg: s.backgroundColor,
              fg: s.color,
              width: e.clientWidth,
              scroll: e.scrollWidth,
              x: rect.x,
              y: rect.y,
              r: rect.right,
              b: rect.bottom,
              text: e.innerText,
            };
          });
          assert.equal(
            style.bg,
            dark ? 'rgba(30, 30, 30, 0.96)' : 'rgba(255, 255, 255, 0.96)',
          );
          assert.equal(style.fg, dark ? 'rgb(241, 241, 241)' : 'rgb(0, 0, 0)');
          assert.match(style.text, /City Survey Records/);
          assert.ok(
            style.x >= 0 &&
              style.y >= 0 &&
              style.r <= width &&
              style.b <= 780 &&
              style.width >= style.scroll - 1,
            JSON.stringify(style),
          );
          if (process.argv[2] && width === 390)
            await p.screenshot({ path: theme + '-' + scheme + '.png' });
        }
        await p.keyboard.press('Escape');
        await tip.waitFor({ state: 'hidden' });
        await p.mouse.move(1, 1);
      }
      if (process.argv[2]) {
        assert.equal(await p.locator('.article-abstract').isVisible(), true);
        const entry = p.locator('#ref-survey');
        const pdf = entry.locator('.reference-file-link');
        const download = entry.locator('.reference-download');
        assert.equal(await pdf.getAttribute('target'), '_blank');
        assert.match(await pdf.getAttribute('title'), /Open PDF in a new tab · \d/);
        assert.match(await download.getAttribute('aria-label'), /Download PDF · \d/);
        assert.equal(
          await download.getAttribute('href'),
          (await pdf.evaluate((el) => el.href)) + '?download=1',
        );
        assert.ok(await download.isVisible());
        if (!touch) {
          await download.hover();
          assert.equal(
            await download.evaluate((el) => getComputedStyle(el).backgroundColor),
            'rgba(0, 0, 0, 0)',
          );
        }
        const copy = entry.locator('.copy-citation-button');
        if (!touch) await copy.hover();
        else await copy.focus();
        const returns = entry.locator('.return-citation');
        assert.equal(await returns.count(), 1);
        assert.equal(
          await entry.locator('.return-citation + .copy-citation-button').count(),
          1,
        );
        assert.equal(
          await returns.evaluate((el) => getComputedStyle(el).backgroundImage),
          'none',
        );
        assert.equal(
          await returns.evaluate((el) => getComputedStyle(el).textDecorationLine),
          'none',
        );
        if (!touch) {
          await returns.hover();
          assert.equal(
            await returns.evaluate((el) => getComputedStyle(el).textDecorationLine),
            'underline',
          );
        }
        // The entry has a hanging indent. Check the text rectangle, since
        // the anchor itself can be outside the button while its glyphs overlap.
        assert.ok(
          await returns.first().evaluate((anchor) => {
            const range = document.createRange();
            range.selectNodeContents(anchor);
            const text = range.getBoundingClientRect();
            const box = anchor.getBoundingClientRect();
            return text.left >= box.left - 1 && text.right <= box.right + 1;
          }),
        );
        const nav = p.locator('.article-contents');
        assert.ok(await nav.getByText('Contents', { exact: true }).isVisible());
        assert.equal(
          await nav.locator('.contents-supplements .section-index').count(),
          0,
        );
        const abstract = p.locator('.article-abstract');
        const box = await nav.boundingBox();
        const intro = await abstract.boundingBox();
        assert.ok(await nav.locator('details[open]').count());
        if (width >= 1024) {
          assert.ok(box.x >= 0 && box.x + box.width < intro.x);
          assert.ok(Math.abs(box.y - intro.y) < 2);
          assert.ok(intro.width >= 500);
        } else {
          assert.ok(intro.y + intro.height <= box.y);
        }
        if (width >= 1761) await checkOpeningClearance(p);
        const summary = nav.locator('summary');
        const startPosition = await summary.boundingBox();
        await summary.click();
        assert.equal(await nav.locator('a').first().isVisible(), false);
        if (width >= 1024) {
          const closed = await nav.boundingBox();
          const expanded = await abstract.boundingBox();
          const position = await summary.boundingBox();
          assert.ok(Math.abs(startPosition.x - position.x) < 1);
          assert.ok(expanded.width >= intro.width);
          if (width >= 1440) {
            assert.ok(closed.x + closed.width < expanded.x);
            assert.ok(Math.abs(expanded.y - closed.y) < 2);
          } else {
            assert.ok(closed.y + closed.height <= expanded.y);
          }
        }
        await summary.press('Enter');
        assert.ok(await nav.locator('a').first().isVisible());
        const child = nav.locator('[data-toc-children] a').first();
        if (await child.count()) {
          const parent = nav.locator('a').first();
          assert.ok((await child.boundingBox()).x > (await parent.boundingBox()).x);
          assert.equal(await child.locator('.section-index').innerText(), '1.1');
          await child.click();
          assert.equal(new URL(p.url()).hash, await child.getAttribute('href'));
          assert.ok(
            await child.evaluate(
              (e) => document.activeElement.id === e.dataset.targetId,
            ),
          );
        }
        assert.equal(await p.locator('#page-metadata summary').count(), 0);
        assert.equal(
          await p
            .locator('#page-metadata .reading-options, [data-save], #cite-article')
            .count(),
          0,
        );
        await checkArticleType(p);
        const description = p.locator('#page-metadata .page-description p');
        if (await description.count()) {
          const style = await description.evaluate((el) => [
            getComputedStyle(el).textAlign,
            parseFloat(getComputedStyle(el).textIndent),
          ]);
          assert.deepEqual(style, ['start', 0]);
        }
        const settings = p.locator('#sidebar .reader-trigger');
        assert.equal(await p.locator('.reading-options').isVisible(), false);
        await settings.click();
        assert.equal(await p.locator('.reading-options').isVisible(), true);
        assert.equal(await p.locator('[name="reader-wide"]').isVisible(), width > 760);
        for (const name of [
          'reader-large',
          'reader-simple',
          'reader-left',
          'reader-wide',
        ]) {
          const button = p.locator('[name="' + name + '"]');
          if (await button.isVisible()) {
            const defaultOn = name === 'reader-wide' && width >= 1024;
            assert.equal(await button.getAttribute('aria-pressed'), String(defaultOn));
            await button.click();
            assert.equal(await button.getAttribute('aria-pressed'), String(!defaultOn));
            if (name === 'reader-large' || name === 'reader-wide')
              await checkArticleType(p);
            assert.ok(
              await p.evaluate(
                () => document.documentElement.scrollWidth <= innerWidth + 1,
              ),
            );
            await button.click();
          }
        }
        await p.keyboard.press('Escape');
        assert.equal(await settings.getAttribute('aria-expanded'), 'false');
        if (width >= 1440) {
          await p.addStyleTag({
            content:
              '#markdownBody section.block { padding-bottom: 65vh } #markdownBody section.block > .heading { margin-bottom: 44vh }',
          });
          await nav.locator('[data-toc-children] a').first().click();
          const widget = p.locator('.reading-progress');
          await widget.waitFor({ state: 'visible' });
          const trail = widget.locator('.rp-trail a');
          await widget
            .locator('.rp-trail a[aria-current]')
            .filter({ hasText: 'Map scales' })
            .waitFor();
          assert.equal(await trail.count(), 2);
          const [parentSize, childSize, stepSize, outlineSize] = await widget.evaluate(
            (el) =>
              [
                '.rp-trail a:first-child',
                '.rp-trail a:last-child',
                '.rp-steps a',
                'button',
              ].map((sel) =>
                parseFloat(getComputedStyle(el.querySelector(sel)).fontSize),
              ),
          );
          assert.equal(childSize, parentSize);
          assert.ok(outlineSize < stepSize && stepSize <= childSize);
          await widget.locator('button').click();
          assert.equal(
            await widget.locator('#section-outline a').count(),
            await nav.locator('a').count(),
          );
          assert.equal(
            await widget
              .locator('#section-outline')
              .evaluate((el) => getComputedStyle(el, '::-webkit-scrollbar').width),
            '6px',
          );
          await widget.locator('#section-outline a[aria-current]').press('Escape');
          assert.equal(
            await widget.locator('button').getAttribute('aria-expanded'),
            'false',
          );
          await checkNavigatorClearance(p, widget);
          const next = widget.locator('[rel="next"]');
          const destination = await next.getAttribute('href');
          await next.click();
          assert.equal(new URL(p.url()).hash, destination);
          await widget
            .locator('.rp-trail a[aria-current]')
            .filter({ hasText: 'Field measurements' })
            .waitFor();
          await widget.locator('[rel="prev"]').click();
          assert.equal(new URL(p.url()).hash, await child.getAttribute('href'));
        }
      }
      if (touch) {
        await link.tap();
        await tip.waitFor({ state: 'visible' });
        await link.tap();
        await tip.waitFor({ state: 'hidden' });
        await link.tap();
        await tip.waitFor({ state: 'visible' });
        await p.touchscreen.tap(2, 2);
        await tip.waitFor({ state: 'hidden' });
        await link.tap();
        await tip.waitFor({ state: 'visible' });
        await jump.tap();
      } else {
        await link.hover();
        await tip.waitFor({ state: 'visible' });
        await jump.click();
      }
      await tip.waitFor({ state: 'hidden' });
      assert.equal(new URL(p.url()).hash, await link.getAttribute('href'));
      await p.locator('.return-citation').first().click();
      assert.match(p.url(), /#cite-occurrence-/);
      await p.mouse.move(1, 1);
      // Enter from the previous focus stop so :focus-visible reflects keyboard use.
      await link.focus();
      await p.keyboard.press('Shift+Tab');
      await p.keyboard.press('Tab');
      await tip.waitFor({ state: 'visible' });
      await p.keyboard.press('Tab');
      assert.ok(await tip.evaluate((el) => el.contains(document.activeElement)));
      await p.keyboard.press('Escape');
      await tip.waitFor({ state: 'hidden' });
      assert.ok(await link.evaluate((el) => el === document.activeElement));
      await p.keyboard.press('Enter');
      assert.equal(new URL(p.url()).hash, await link.getAttribute('href'));
      if (!touch) {
        await p.locator('.return-citation').first().click();
        await link.click();
        assert.equal(new URL(p.url()).hash, await link.getAttribute('href'));
      }
      if (process.argv[2]) {
        if (width === 1440) await checkTableScroll(p);
        // A clipped main element can mask a footer wider than the viewport.
        await p.evaluate(() =>
          window.scrollTo(0, document.documentElement.scrollHeight),
        );
        await p.evaluate(
          () =>
            new Promise((done) =>
              requestAnimationFrame(() => requestAnimationFrame(done)),
            ),
        );
        const clipped = await p.locator('.footer-nav a').evaluateAll((links) => {
          if (!links.length) return ['missing footer'];
          return links
            .filter((link) => {
              const box = link.getBoundingClientRect();
              const hit = document.elementFromPoint(
                box.left + box.width / 2,
                box.top + box.height / 2,
              );
              return box.left < 0 || box.right > innerWidth + 1 || !link.contains(hit);
            })
            .map((link) => link.textContent);
        });
        assert.deepEqual(clipped, [], 'Footer links clipped or covered at ' + width);
      }
      assert.deepEqual(errors, []);
      console.log(width, 'passed 6 theme combinations, Escape, keyboard and anchor');
      await p.close();
    }
  } finally {
    await browser.close();
  }
}
run().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
