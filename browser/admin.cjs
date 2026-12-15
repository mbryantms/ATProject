/* global URL, process, document, window, getComputedStyle, console, setTimeout, Buffer, navigator */
// Read-only navigation plus unsaved editor actions on an isolated fixture.
// Supply ADMIN_TEST_URL (a local post change URL) and ADMIN_TEST_SESSION.
const assert = require('node:assert/strict');
const { chromium } = require('playwright');
const url = new URL(process.env.ADMIN_TEST_URL);
assert.ok(['localhost', '127.0.0.1', '[::1]'].includes(url.hostname));
assert.ok(process.env.ADMIN_TEST_SESSION);
async function check(browser) {
  const p = await browser.newPage();
  await p
    .context()
    .addCookies([
      { name: 'sessionid', value: process.env.ADMIN_TEST_SESSION, url: url.origin },
    ]);
  const errors = [];
  p.on('pageerror', (e) => {
    errors.push(e.message);
    console.error(e.stack, p.url());
  });
  p.on('response', (r) => {
    if (r.status() >= 400) console.error(r.status(), new URL(r.url()).pathname);
  });
  p.on('requestfailed', (r) => {
    if (r.resourceType() === 'script' || r.resourceType() === 'stylesheet')
      console.error(r.failure(), r.url());
  });
  p.setDefaultTimeout(18000);
  await p.route('**/*', (route) =>
    new URL(route.request().url()).origin === url.origin
      ? route.continue()
      : route.abort(),
  );
  // This test uses a disposable form. Never create recovery data for it.
  await p.route('**/recovery/', (route) =>
    route.fulfill({ json: { version: 'test' } }),
  );
  // The test database stores file names only. Serve a large intrinsic image
  // to catch regressions even on a machine with an empty media directory.
  await p.route('**/assets/*.webp', (route) =>
    route.fulfill({
      contentType: 'image/svg+xml',
      body: '<svg xmlns="http://www.w3.org/2000/svg" width="2400" height="1800"/>',
    }),
  );
  for (const width of [1440, 1024, 844, 768, 390, 320]) {
    await p.setViewportSize({ width, height: width === 844 ? 390 : 900 });
    await p.emulateMedia({
      colorScheme: [390, 1024].includes(width) ? 'dark' : 'light',
      reducedMotion: width === 768 ? 'reduce' : 'no-preference',
    });
    const classic = new URL(url);
    classic.searchParams.set('studio', '0');
    await p.goto(classic.href);
    assert.equal(new URL(p.url()).pathname, classic.pathname);
    await p.waitForSelector('.desk-bar .atp-drawer-toggle');
    assert.equal(await p.locator('.desk-state').textContent(), '');
    assert.ok(await p.evaluate(() => document.body.scrollWidth <= window.innerWidth));
    await p.locator('[data-md-helper-open]').click();
    const help = p.locator('.mdh-overlay');
    const items = await p.evaluate(
      () =>
        JSON.parse(
          document.querySelector('[data-cm-cheatsheet]').dataset.cmCheatsheet,
        ).flatMap((s) => s.items).length,
    );
    assert.equal(await help.locator('.mdh-item').count(), items);
    if (width > 767) await help.getByRole('button', { name: /^Tables/ }).click();
    else await help.locator('select').selectOption('Tables');
    assert.equal(await help.locator('.mdh-section').textContent(), 'Tables');
    await help.locator('.mdh-search').fill('nonsensequery');
    await help.locator('.mdh-empty').waitFor();
    await p.keyboard.press('Escape');
    await p.waitForFunction(
      () => document.readyState === 'complete' && window.__atpMarkdownEditorView,
    );
    await p.locator('.mk-cite-picker-btn').click();
    await p.locator('.mk-cite-row').first().waitFor();
    await p.locator('#mk-locator').fill('p. 4');
    const syntax = await p.locator('#mk-syntax').textContent();
    await p.keyboard.press('Enter');
    assert.ok(syntax.endsWith(', p. 4]'));
    assert.ok((await p.locator('[data-cm-cheatsheet]').inputValue()).includes(syntax));
    assert.equal(await p.locator('.desk-state').textContent(), 'Unsaved changes');
    await p.locator('.atp-drawer-toggle').click();
    await p.locator('.atp-drawer-tab.active').waitFor();
    assert.ok(
      await p.locator('.atp-drawer-tab.active').evaluate((el) => {
        const style = getComputedStyle(el);
        return style.color !== style.backgroundColor;
      }),
    );
    await p.keyboard.press('Escape');
    await p.locator('.desk-jump').selectOption({ label: 'Article details' });
    assert.ok(await p.locator('#id_slug').isVisible());
    await p.locator('.desk-actions .markdown-preview-btn').click();
    await p.locator('#markdown-preview-modal[open]').waitFor();
    await p
      .frameLocator('#markdown-preview-iframe')
      .locator('article #page-metadata')
      .waitFor();
    await p.locator('#markdown-preview-close').click();
    const key = '@missingcheck882177';
    await p.evaluate((key) => {
      const view = window.__atpMarkdownEditorView;
      view.dispatch({
        changes: {
          from: 0,
          to: view.state.doc.length,
          insert: 'A 🌊\n\nSecond line [' + key + '].',
        },
      });
      document.querySelector('.desk-checklist').open = true;
    }, key);
    await p.locator('.desk-checklist button').filter({ hasText: key }).first().click();
    assert.equal(
      await p.evaluate(() => {
        const view = window.__atpMarkdownEditorView;
        const { from, to } = view.state.selection.main;
        return view.state.sliceDoc(from, to);
      }),
      key,
    );
  }
  // Intercept submission at the form so this probe cannot save or discard.
  // Inspect the browser's actual implicit submitter, including hidden tabs.
  async function checkEnter(selector) {
    await p.locator(selector).evaluate((input) => {
      input.form.addEventListener(
        'submit',
        (event) => {
          event.preventDefault();
          event.stopImmediatePropagation();
          input.dataset.enterAction = event.submitter?.name || '';
        },
        { capture: true, once: true },
      );
    });
    await p.locator(selector).press('Enter');
    assert.match(
      await p.locator(selector).getAttribute('data-enter-action'),
      /^_(save|continue)$/,
    );
    assert.equal(await p.locator('[type=submit][name=_discard_copy]').count(), 0);
  }
  const studio = new URL(url);
  studio.searchParams.set('studio', '1');
  for (const width of [1440, 1024, 844, 768, 390, 320]) {
    await p.setViewportSize({ width, height: width === 844 ? 390 : 900 });
    await p.emulateMedia({
      colorScheme: [390, 1024].includes(width) ? 'dark' : 'light',
      reducedMotion: width === 768 ? 'reduce' : 'no-preference',
    });
    await p.goto(studio.href);
    await p.waitForSelector('.st-tools');
    if (width === 768)
      await p.evaluate(() => (document.documentElement.style.fontSize = '125%'));
    await p.evaluate(
      (mode) => {
        document.documentElement.dataset.theme = mode;
      },
      width === 390 ? 'dark' : width === 320 ? 'light' : 'auto',
    );
    const tab = (name) => p.getByRole('tab', { name, exact: true }).click();
    await p.waitForFunction(
      () => document.readyState === 'complete' && window.__atpMarkdownEditorView,
    );
    await p.locator('.mk-cite-picker-btn').evaluate((el) => el.click());
    await p.waitForSelector('.mk-cite-row');
    await p.waitForSelector('.rs-preview .rs-bar strong:has-text("·")');
    await p.selectOption('[aria-label="Locator type"]', { label: 'Chapter' });
    await p.fill('#mk-locator', '3');
    assert.match(await p.innerText('#mk-syntax'), /, ch\. 3\]$/);
    await p.fill('#mk-locator', '3; @other');
    assert.ok(
      await p
        .getByRole('button', { name: 'Insert citation', exact: true })
        .isDisabled(),
    );
    await p.fill('#mk-locator', '3');
    await p.fill('#mk-cite-search', 'New book for unsaved preview only');
    await p.getByText('Review new source', { exact: true }).click();
    await p.waitForSelector('.rs-preview:has-text("Manual entry")');
    assert.ok(
      await p
        .locator('#mk-cite-modal')
        .evaluate((el) => el.scrollWidth <= el.clientWidth),
    );
    await p.keyboard.press('Escape');
    await checkEnter('#id_title');
    await p.fill('#id_title', 'Title kept across tabs');
    await tab('Details');
    await checkEnter('#id_slug');
    await checkEnter('#id_canonical_url');
    await p.fill('#id_description', 'A short summary');
    for (const name of ['Research', 'Presentation', 'History', 'Write']) {
      await tab(name);
      if (name === 'Research') {
        const cited = p.locator('#citations-group tr.has_original').first();
        await cited.locator('.field-source_display').waitFor();
        assert.ok(!(await cited.locator('.original p').isVisible()));
        assert.ok(await cited.locator('textarea').first().getAttribute('aria-label'));
        const group = p.locator('#citations-group');
        assert.ok(await group.evaluate((el) => el.scrollWidth <= el.clientWidth + 1));
        const row = p.locator('#similar_outgoing-group tr.has_original').first();
        await row.locator('.field-target_post_link a').waitFor();
        assert.ok(!(await row.locator('.original p').isVisible()));
        assert.ok(
          await row.locator('.field-score p').evaluate((el) => {
            const range = document.createRange();
            range.selectNodeContents(el);
            return range.getClientRects().length === 1;
          }),
        );
      }
      assert.ok(
        await p.evaluate(() => document.body.scrollWidth <= window.innerWidth),
        name,
      );
    }
    assert.equal(await p.inputValue('#id_title'), 'Title kept across tabs');
    await p.click('[data-md-helper-open]');
    await p.waitForSelector('.mdh-overlay[open]');
    await p.keyboard.press('Escape');
    assert.ok(
      await p
        .locator('[data-md-helper-open]')
        .evaluate((el) => el === document.activeElement),
      'Markdown help should restore focus',
    );
    if (width === 1440) {
      await p.locator('[data-studio-media]').first().click();
      await p.locator('.atp-drawer-tab').filter({ hasText: 'Library' }).click();
      const buttons = p.locator('.atp-card-actions button');
      await buttons.first().waitFor();
      assert.equal(await buttons.count(), 4);
      assert.ok(
        await buttons.evaluateAll((items) =>
          items.every((el) => {
            const r = document.createRange();
            r.selectNodeContents(el);
            const text = r.getBoundingClientRect(),
              box = el.getBoundingClientRect();
            return (
              Math.abs(text.top + text.bottom - box.top - box.bottom) <= 3 &&
              Math.abs(text.left + text.right - box.left - box.right) <= 3
            );
          }),
        ),
      );
      await buttons.filter({ hasText: 'Edit' }).first().click();
      const editPanel = p.locator('.atp-card-edit');
      const square = editPanel.getByAltText('Square crop preview');
      await square.waitFor();
      await editPanel.getByLabel('Title', { exact: true }).fill('Pending caption test');
      await editPanel.getByLabel('Focal X (%)').fill('100');
      await editPanel.getByLabel('Focal Y (%)').fill('50');
      assert.equal(
        await square.evaluate((img) => img.style.objectPosition),
        '100% 50%',
      );
      await editPanel.getByText('Clear focal point').click();
      assert.equal(await square.evaluate((img) => img.style.objectPosition), '50% 50%');
      assert.equal(
        await editPanel.getByLabel('Title', { exact: true }).inputValue(),
        'Pending caption test',
      );
      await editPanel.getByText('Cancel').click();
      let calls = 0;
      await p.route('**/upload-asset/', async (route) => {
        if (route.request().method() !== 'POST') return route.fallback();
        calls++;
        await new Promise((r) => setTimeout(r, 600));
        await route.fulfill({
          status: calls === 1 ? 400 : 200,
          json: calls === 1 ? { error: 'Simulated failure' } : { ok: true },
        });
      });
      const drawer = p.locator('.atp-asset-drawer');
      await drawer.locator('input[type=file]').setInputFiles({
        name: 'example.jpg',
        mimeType: 'image/jpeg',
        buffer: Buffer.from('dummy upload'),
      });
      await p.waitForSelector('.op-upload progress');
      await drawer.getByRole('button', { name: 'Retry failed uploads' }).click();
      await drawer
        .getByText(/1 of 1 uploaded/)
        .first()
        .waitFor();
      assert.equal(calls, 2);
      await p.keyboard.press('Escape');
      await p.unroute('**/upload-asset/');
    }
    await tab('Details');
    assert.equal(await p.inputValue('#id_description'), 'A short summary');
    assert.ok(await p.evaluate(() => document.body.scrollWidth <= window.innerWidth));
  }
  const manage = new URL('../../../../', url);
  const open = async (path) => {
    await p.goto(new URL(path, manage).href);
    await p.waitForSelector('#studio-navigation button');
  };
  if (process.env.ADMIN_TEST_PAGE) {
    await open(process.env.ADMIN_TEST_PAGE + '?compare=shared');
    const choose = p.locator('input[name="_take"][value="content"]');
    await choose.press('Space');
    assert.ok(await choose.isChecked());
    await p.getByRole('button', { name: 'Review in editor' }).press('Enter');
    await p.locator('.desk-stage[data-preview]').waitFor();
    assert.equal(await p.inputValue('#id_title'), 'About');
    assert.equal(await p.inputValue('#id_content'), 'Draft content');
    assert.ok(
      await p.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth),
    );
    await open(process.env.ADMIN_TEST_PAGE);
    await p.waitForSelector('.st-tools');
    assert.equal(await p.locator('[data-confirm-discard]').count(), 1);
    await checkEnter('#id_title');
    await p.getByRole('tab', { name: 'Details', exact: true }).click();
    await checkEnter('#id_slug');
  }
  await open('engine/page/add/?workspace=history');
  await p.waitForSelector('.st-tools');
  await checkEnter('#id_title');
  assert.equal(await p.locator('[data-workspace]:visible').count(), 1);
  await p.getByRole('button', { name: 'More actions' }).click();
  assert.equal(await p.getByRole('menuitem', { name: 'Add revision note' }).count(), 0);
  await p.keyboard.press('Escape');
  await open('engine/post/add/');
  await p.waitForFunction(() => window.__atpMarkdownEditorView);
  const editorText = () =>
    p.evaluate(() => window.__atpMarkdownEditorView.state.doc.toString());
  const edit = async (text, anchor, head = anchor) =>
    p.evaluate(
      ([text, anchor, head]) => {
        const view = window.__atpMarkdownEditorView;
        view.dispatch({
          changes: { from: 0, to: view.state.doc.length, insert: text },
          selection: { anchor, head },
        });
        view.focus();
      },
      [text, anchor, head],
    );
  const picker = p.locator('.mdh-overlay');
  for (const width of [1280, 375]) {
    await p.setViewportSize({ width, height: 840 });
    await edit('[Map](https://example.org "Read this"){.sample .icon-not}', 2);
    await p.keyboard.press('Control+/');
    await picker.locator('.mdh-search').fill('youtu.be');
    const sample = picker.locator('.icon-specimen[data-link-icon="youtube"]');
    await sample.waitFor();
    assert.ok(
      await sample.evaluate((el) =>
        getComputedStyle(el, '::after').backgroundImage.includes('youtube.'),
      ),
    );
    assert.ok(await picker.evaluate((el) => el.scrollWidth <= el.clientWidth));
    await p.keyboard.press('Enter');
    assert.equal(
      await editorText(),
      '[Map](https://example.org "Read this"){.sample link-icon="youtube"}',
    );
    await p.click('[data-md-helper-open]');
    await picker.getByText('Automatic', { exact: true }).click();
    assert.equal(await editorText(), '[Map](https://example.org "Read this"){.sample}');
    await edit('Map', 0, 3);
    await p.click('[data-md-helper-open]');
    if (width > 767) await picker.getByRole('button', { name: /^Link icons/ }).click();
    else await picker.locator('select').selectOption('Link icons');
    await picker.locator('.mdh-search').fill('newspaper');
    await p.keyboard.press('Enter');
    assert.equal(await editorText(), '[Map](https://){link-icon="newspaper"}');
  }
  await p.setViewportSize({ width: 1280, height: 840 });
  await p.fill('#id_title', 'Link icons');
  await edit(
    require('node:fs').readFileSync('posts-md/lorem-ipsum-link-icons.md', 'utf8'),
    0,
  );
  await p.click('[aria-label="Preview"]');
  const iconFrame = p.frameLocator('#markdown-preview-iframe');
  await iconFrame.locator('a[data-link-icon="youtube"]').waitFor();
  await iconFrame.locator('.icon-entry').first().waitFor();
  const catalog = require('../frontend/link-icons.json');
  assert.equal(
    await iconFrame.locator('.icon-entry').count(),
    Object.keys({ ...catalog.local, ...catalog.brands, ...catalog.symbols, EPUB: '' })
      .length,
  );
  await p.click('#markdown-preview-close');
  await open('');
  await p.getByRole('tab', { name: 'All tools' }).click();
  await p.keyboard.press('Control+k');
  await p.locator('[cmdk-input]').fill('Posts');
  await p.keyboard.press('Enter');
  await p.waitForSelector('.su-filters');
  await p.setViewportSize({ width: 1280, height: 900 });
  const listChoice = p.locator('.actions .su-choice [role=combobox]').first();
  await listChoice.waitFor();
  assert.ok(
    await listChoice.evaluate(
      (el) =>
        el.getBoundingClientRect().right -
          el.querySelector('svg').getBoundingClientRect().right >=
        9,
    ),
  );
  await p.locator('.su-filter').filter({ hasText: 'Status' }).first().click();
  await p.locator('[cmdk-item]').filter({ hasText: 'Published' }).first().click();
  await p.waitForURL(/status__exact=published/);
  for (const report of ['assetmetadata', 'assetrendition']) {
    await open('engine/' + report + '/');
    const list = p.locator('.su-media-report');
    await list.waitFor();
    for (const width of [1440, 390]) {
      await p.setViewportSize({ width, height: 840 });
      assert.ok(
        await list.evaluate(
          (el) => el.parentElement.scrollWidth <= el.parentElement.clientWidth,
        ),
      );
      const img = list.locator('.mk-report-thumb').first();
      assert.deepEqual(
        await img.evaluate((el) => [el.tagName, el.offsetWidth, el.offsetHeight]),
        ['IMG', 40, 40],
      );
      assert.ok(
        await list
          .locator('tbody tr')
          .first()
          .evaluate((el) => el.offsetHeight < (window.innerWidth > 1000 ? 80 : 255)),
      );
    }
    await p.setViewportSize({ width: 1280, height: 900 });
  }
  for (const model of ['post', 'asset', 'source']) {
    await open('engine/' + model + '/');
    const list = p.locator('#result_list.su-records');
    await list.waitFor();
    for (const width of [1280, 390, 320]) {
      await p.setViewportSize({ width, height: 900 });
      assert.ok(
        await list.evaluate(
          (el) => el.parentElement.scrollWidth <= el.parentElement.clientWidth,
        ),
        model + ' at ' + width,
      );
    }
    await p.setViewportSize({ width: 1280, height: 900 });
  }
  await p.evaluate(() =>
    Object.defineProperty(navigator, 'clipboard', {
      configurable: true,
      value: { writeText: () => Promise.reject(new Error('blocked')) },
    }),
  );
  const copy = p.locator('button.mk-copy-btn[data-clipboard-text]').first();
  const reference = await copy.getAttribute('data-clipboard-text');
  const fallback = p.waitForEvent('dialog').then(async (d) => {
    const text = d.defaultValue();
    await d.dismiss();
    return text;
  });
  await copy.click();
  assert.equal(await fallback, reference);
  assert.ok(!(await copy.evaluate((el) => el.classList.contains('mk-copied'))));
  for (const path of [
    'engine/asset/add/',
    'engine/source/add/',
    'engine/tag/add/',
    'engine/page/add/',
  ]) {
    await open(path);
    if (path === 'engine/source/add/') {
      await p.route('**/create-source/', (r) =>
        r.fulfill({
          json: {
            fields: {
              title: 'Suggested',
              authors: [{ family: 'Rivera' }],
              issued_date: { 'date-parts': [[1999]] },
              source_type: 'book',
            },
            time: '2026-01-01',
            resolver: 'Crossref',
          },
        }),
      );
      await p.fill('#id_title', 'Reviewed title');
      await p.fill('#id_doi', '10.1234/demo');
      await p.getByText('Look up DOI', { exact: true }).click();
      await p.getByText('Apply selected fields', { exact: true }).click();
      assert.equal(await p.inputValue('#id_title'), 'Reviewed title');
      assert.deepEqual(JSON.parse(await p.inputValue('#id_authors')), [
        { family: 'Rivera' },
      ]);
      assert.deepEqual(JSON.parse(await p.inputValue('#id_issued_date')), {
        'date-parts': [[1999]],
      });
      const authors = p.locator('.field-authors');
      await authors.getByText('Remove', { exact: true }).click();
      await authors.getByText('Undo removal', { exact: true }).click();
      assert.equal(await authors.locator('[data-key=family]').inputValue(), 'Rivera');
      await p.unroute('**/create-source/');
      await p.getByRole('tab', { name: 'Files', exact: true }).click();
      await p.locator('#files-group .add-row a').click();
      assert.equal(await p.locator('#id_files-0-is_public').isChecked(), false);
    }
    const tabs = p.getByRole('tab');
    assert.ok((await tabs.count()) >= 3, path);
    for (const tab of await tabs.all()) {
      await tab.click();
      assert.ok(
        await p.evaluate(
          () => document.documentElement.scrollWidth <= window.innerWidth,
        ),
        path,
      );
    }
  }
  await p.getByRole('tab', { name: 'Write' }).click();
  await p.fill('#id_title', 'Preview title');
  await p.evaluate(() => {
    const view = window.__atpMarkdownEditorView;
    view.dispatch({
      changes: {
        from: 0,
        to: view.state.doc.length,
        insert: 'Preview **unsaved** text.',
      },
    });
  });
  await p.click('[aria-label="Preview"]');
  const frame = p.frameLocator('#markdown-preview-iframe');
  await frame.locator('#markdownBody strong').first().waitFor();
  assert.equal(
    await frame.locator('#markdownBody strong').first().textContent(),
    'unsaved',
  );
  await p.click('#markdown-preview-close');
  // Django creates dual lists on window load. An equal foreground and
  // background can look like an empty header even to automated scanners.
  if (process.env.ADMIN_TEST_ASSET) {
    await open(process.env.ADMIN_TEST_ASSET);
    await p.getByRole('tab', { name: 'Organize' }).click();
    const pickerTags = p.locator('.field-asset_tags .selector');
    await pickerTags.waitFor();
    const filter = pickerTags.locator('#id_asset_tags_selected_input');
    const warning = pickerTags.locator('.list-footer-display');
    const dirty = p.locator('.su-record-actions [role=status]');
    await pickerTags
      .locator('.selector-chosen select')
      .selectOption({ label: 'Archives' });
    await filter.pressSequentially('zzz');
    await warning.waitFor();
    for (const [mode, scheme, width] of [
      ['light', 'dark', 1280],
      ['dark', 'light', 1280],
      ['auto', 'dark', 390],
      ['auto', 'light', 320],
    ]) {
      await p.setViewportSize({ width, height: 900 });
      await p.emulateMedia({ colorScheme: scheme });
      await p.evaluate(
        (theme) => (document.documentElement.dataset.theme = theme),
        mode,
      );
      const ratios = await pickerTags.evaluate((el) => {
        const luminance = (color) => {
          const [r, g, b] = color.match(/\d+/g).map((value) => {
            const v = Number(value) / 255;
            return v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4;
          });
          return 0.2126 * r + 0.7152 * g + 0.0722 * b;
        };
        const result = [];
        for (const box of el.querySelectorAll(
          '.selector-available-title,.selector-chosen-title,.list-footer-display',
        )) {
          const bg = luminance(getComputedStyle(box).backgroundColor);
          for (const child of box.querySelectorAll('label,.helptext,span')) {
            const fg = luminance(getComputedStyle(child).color);
            result.push((Math.max(bg, fg) + 0.05) / (Math.min(bg, fg) + 0.05));
          }
        }
        return result;
      });
      assert.equal(ratios.length, 6);
      assert.ok(
        Math.min(...ratios) >= 4.5,
        mode + ' ' + scheme + ' contrast ' + ratios,
      );
      assert.ok(
        await p.evaluate(
          () => document.documentElement.scrollWidth <= window.innerWidth,
        ),
      );
    }
    await warning.press('Enter');
    assert.equal(await filter.inputValue(), '');
    assert.equal(await dirty.count(), 0);
    await pickerTags.locator('.selector-chooseall').click();
    await dirty.waitFor();
    const chosen = pickerTags.locator('.selector-chosen select');
    assert.equal(await chosen.locator('option').count(), 2);
    await chosen.selectOption({ label: 'Illustrations' });
    await pickerTags.locator('.selector-remove').click();
    assert.equal(await chosen.locator('option').count(), 1);
    await pickerTags
      .locator('.selector-available select')
      .selectOption({ label: 'Illustrations' });
    await pickerTags.locator('.selector-add').click();
    assert.equal(await chosen.locator('option').count(), 2);
  }
  assert.deepEqual(errors, []);
}
(async () => {
  const b = await chromium.launch({ executablePath: process.env.CHROMIUM });
  try {
    await check(b);
    console.log('Admin editor browser checks passed');
  } finally {
    await b.close();
  }
})().catch((err) => {
  console.error(err);
  process.exitCode = 1;
});
