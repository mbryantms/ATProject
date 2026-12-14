// Enhance the server-rendered form in place. Preserve Django's field names,
// related-object links, inline management forms and validation messages.
(() => {
  const form = document.querySelector('#content-main > form[id$="_form"]');
  if (!form || document.body.classList.contains('popup')) return;
  if (document.getElementById('studio-root')) return;
  const fields = [...form.querySelectorAll(':scope > div > fieldset')];
  const byId = (id) => document.getElementById('id_' + id);
  const row = (name) => form.querySelector('.form-row.field-' + name);
  const make = (tag, cls, text) => {
    const el = document.createElement(tag);
    el.className = cls;
    if (text) el.textContent = text;
    return el;
  };
  const button = (text, action) => {
    const node = make('button', 'desk-button', text);
    node.type = 'button';
    node.addEventListener('click', action);
    return node;
  };
  function disclose(section, label) {
    const details = make('details', 'desk-section');
    details.append(make('summary', '', label));
    section.before(details);
    details.append(section);
    if (section.querySelector('.errorlist,.errors')) details.open = true;
    return details;
  }
  function reveal(target) {
    for (let node = target; node; node = node.parentElement) {
      if (node.tagName === 'DETAILS') node.open = true;
    }
    target.scrollIntoView({ block: 'start' });
    const focus = target.querySelector(
      'summary, input:not([type=hidden]), select, textarea, button',
    );
    focus?.focus({ preventScroll: true });
  }
  if (form.id === 'asset_form' && byId('file')) {
    row('file').before(
      make(
        'p',
        'desk-upload-tip',
        'Media files are public by default. Add a clear title, alt text for images and credit where appropriate. Store private research files under Sources.',
      ),
    );
  }
  if (form.id === 'sitesettings_form') {
    fields[0]?.before(
      make(
        'p',
        'desk-note',
        'Changes here affect the entire site. Review scheduling and sharing settings before saving.',
      ),
    );
  }
  const actions = form.querySelector('.desk-actions');
  const textarea = form.querySelector('textarea[data-cm-markdown-editor]');
  const title = byId('title')?.closest('.fieldBox');
  const writer = textarea && title && actions?.querySelector('input[name=_continue]');
  const sections = [];
  if (writer) {
    const isPost = form.id === 'post_form';
    const root = make('div', 'desk-grid');
    const writing = make('section', 'desk-writing');
    const aside = make('aside', 'desk-inspector');
    root.append(writing, aside);
    fields[0].before(root);
    const titleRow = title.closest('.form-row');
    // A grouped field's validation may live on the original row.
    writing.append(title);
    titleRow.classList.remove('field-title');
    byId('title').placeholder = isPost ? 'Post title' : 'Page title';
    if (isPost) {
      const identity = button('', () => reveal(row('author')));
      const updateIdentity = () => {
        identity.textContent = [
          byId('author').selectedOptions[0]?.textContent || 'Choose author',
          byId('language').value || 'Language',
          'Edit details',
        ].join('  ·  ');
      };
      updateIdentity();
      identity.classList.add('desk-byline');
      writing.append(identity);
      form.addEventListener('change', updateIdentity);
      window.django?.jQuery(byId('author')).on('change', updateIdentity);
    } else writing.append(titleRow);
    const bar = make('div', 'desk-bar');
    const content = textarea.closest('.form-row');
    const editor = make('div', 'desk-editor');
    const stats = make('div', 'desk-stats');
    const count = make('span', '');
    stats.append(
      count,
      make(
        'span',
        '',
        textarea.dataset.cmUploadUrl
          ? 'Paste or drop files to upload public media'
          : 'Markdown',
      ),
    );
    const trackWords = () => {
      const words = textarea.value.match(/\S+/g)?.length || 0;
      count.textContent = words.toLocaleString() + (words === 1 ? ' word' : ' words');
    };
    trackWords();
    let wordTimer;
    textarea.addEventListener('input', () => {
      clearTimeout(wordTimer);
      wordTimer = setTimeout(trackWords, 150);
    });
    editor.append(bar, content, stats);
    writing.append(editor);
    const helper = form.querySelector('[data-md-helper-open]');
    const cite = form.querySelector('.mk-cite-controls');
    const preview = form.querySelector('.markdown-preview-controls');
    const top = actions.querySelector('.submit-row');
    const dirty = make('span', 'desk-state');
    dirty.setAttribute('role', 'status');
    top.prepend(dirty);
    const save = top.querySelector('[name=_continue]');
    const protectedPost = actions.dataset.protected === 'yes';
    const apply = top.querySelector('[name=_apply_post]');
    save.title = 'Save and continue editing';
    if (preview) {
      preview.querySelector('button').textContent = 'Preview';
      preview.title =
        'Render unsaved Markdown with site styles. Includes the byline, outline, sources and math.';
      save.before(preview);
    }
    if (cite) {
      cite.querySelector('button').textContent = 'Cite a source';
      bar.append(cite);
    }
    if (helper) {
      helper.textContent = 'Markdown help';
      helper.title = 'Search syntax and insert examples (Ctrl or ⌘ + /)';
      bar.append(helper);
      helper.addEventListener('click', () => {
        if (!window.__atpMarkdownHelper) reveal(row('markdown_cheatsheet'));
      });
    }
    // Keep dialogs outside collapsed fieldsets and away from form submission.
    for (const id of ['mk-cite-modal', 'markdown-preview-modal']) {
      const modal = document.getElementById(id);
      if (modal) document.body.append(modal);
    }
    for (const name of ['preview_controls', 'cite_picker_controls'])
      row(name).hidden = true;
    const panel = (label) => {
      const part = make('section', 'desk-panel');
      part.append(make('h2', '', label));
      aside.append(part);
      return part;
    };
    const publication = panel('Publication');
    const outcome = make('p', 'desk-note');
    outcome.setAttribute('aria-live', 'polite');
    publication.append(row(isPost ? 'status' : 'is_active'), outcome);
    if (apply) {
      const mobileApply = button('Publish changes', () => form.requestSubmit(apply));
      mobileApply.classList.add('desk-mobile-apply');
      publication.append(mobileApply);
    }
    if (isPost) {
      publication.append(
        button('Schedule & expiration', () => reveal(row('published_at'))),
      );
      const research = panel('Evidence & review');
      const evidence = byId('evidence_note');
      evidence.placeholder = 'What do the sources establish? Where are the gaps?';
      research.append(row('research_review'), row('evidence_note'));
      const reviewHelp = byId('research_review_helptext');
      reviewHelp.textContent =
        'Require an evidence note and check citations, media, alt text and Markdown before publishing or scheduling.';
      const assessment = panel('Editorial assessment');
      assessment.append(row('certainty'));
      const guide = make('details', 'desk-guide');
      guide.append(
        make('summary', '', 'How should I rate these?'),
        byId('certainty_helptext'),
        byId('importance_helptext'),
      );
      assessment.append(guide);
    }
    function updateStatus() {
      if (!isPost) {
        if (protectedPost) {
          save.value = 'Save working copy';
          outcome.textContent = apply
            ? 'Saving a copy leaves the current page unchanged.'
            : 'The saved page changed. Review your copy below.';
          if (apply) {
            apply.value = byId('is_active').checked
              ? 'Publish changes'
              : 'Take offline';
            publication.querySelector('.desk-mobile-apply').textContent = apply.value;
          }
          return;
        }
        save.value = byId('is_active').checked
          ? 'Save active page'
          : 'Save inactive page';
        outcome.textContent = byId('is_active').checked
          ? 'Saving makes this page available on the site.'
          : 'This page will stay off the site.';
        return;
      }
      const status = byId('status').value;
      const audience = {
        public: 'Listed publicly.',
        unlisted: 'Anyone with the link can read it.',
        private: 'Only staff can read it.',
      }[byId('visibility').value];
      const live = actions.dataset.original === 'published';
      save.value = {
        draft: 'Save draft',
        scheduled: 'Save schedule',
        published: live ? 'Update publication' : 'Publish',
        archived: 'Save as archived',
      }[status];
      outcome.textContent = {
        draft: live
          ? 'Applying Draft takes this post offline.'
          : 'Drafts are visible only to staff.',
        scheduled:
          actions.dataset.scheduled === 'yes'
            ? 'Set the publication date and time in New York time. ' + audience
            : 'Automatic publishing is off in Site settings. This post will remain scheduled.',
        published:
          (live
            ? 'Saving updates this publication directly. '
            : 'Publishing follows the dates below. ') + audience,
        archived: 'Archived posts are removed from public view.',
      }[status];
      if (live && status === 'scheduled')
        outcome.textContent =
          'Applying Scheduled takes this post offline. ' + outcome.textContent;
      if (protectedPost) {
        const next = save.value;
        save.value = 'Save working copy';
        save.title = 'Keep editing without changing the published version';
        if (apply)
          apply.value =
            {
              draft: 'Take offline',
              published: 'Publish changes',
              scheduled: 'Reschedule',
              archived: 'Archive post',
            }[status] || next;
        if (apply)
          publication.querySelector('.desk-mobile-apply').textContent = apply.value;
        outcome.textContent =
          'Saving a working copy leaves the current post unchanged. ' +
          (status === 'published'
            ? 'On publication, the selected dates apply. ' + audience
            : outcome.textContent);
      }
      if (protectedPost && !apply)
        outcome.textContent =
          'The saved post changed. Review your copy before discarding it below.';
      if (actions.dataset.trashed === 'yes') {
        outcome.textContent =
          'This post is in the trash. Restore it from Posts to make it available.';
        if (!protectedPost) save.value = 'Save changes';
      }
    }
    updateStatus();
    form.addEventListener('change', updateStatus);
    if (isPost) {
      const name = byId('title');
      function fitTitle() {
        name.title = name.value;
      }
      name.addEventListener('input', fitTitle);
      fitTitle();
    }
    form.classList.add('desk-bound');
    let changed = false;
    // Django initializes select widgets and native formsets during page load.
    let ready = false;
    window.addEventListener(
      'load',
      () => {
        ready = true;
      },
      { once: true },
    );
    function markDirty(event) {
      if (
        !ready ||
        (event.target !== textarea &&
          !event.target.name &&
          !event.target.closest('.inline-group'))
      )
        return;
      changed = true;
      dirty.textContent = 'Unsaved changes';
      form.dispatchEvent(new Event('desk:edited'));
    }
    form.addEventListener('input', markDirty);
    form.addEventListener('change', markDirty);
    window.django?.jQuery(form).on('change', 'select.admin-autocomplete', markDirty);
    for (const name of ['formset:added', 'formset:removed'])
      form.addEventListener(name, () => {
        if (!ready) return;
        changed = true;
        dirty.textContent = 'Unsaved changes';
        form.dispatchEvent(new Event('desk:edited'));
      });
    window.addEventListener('beforeunload', (e) => {
      if (changed) {
        e.preventDefault();
        e.returnValue = true;
      }
    });
    form.addEventListener('submit', (e) => {
      if (textarea.dataset.uploading > 0) {
        e.preventDefault();
        dirty.textContent = 'Wait for uploads to finish';
        return;
      }
      if (
        e.submitter?.name === '_apply_post' &&
        !window.confirm(
          !isPost
            ? byId('is_active').checked
              ? 'Publish these page changes?'
              : 'Take this page offline?'
            : 'Apply these edits to the saved post now? Status will be ' +
                byId('status').value +
                ' and visibility will be ' +
                byId('visibility').value +
                '.',
        )
      )
        e.preventDefault();
      if (!e.defaultPrevented) changed = false;
    });
    sections.push(['Writing', writing], ['Publication', aside]);
    if (isPost)
      sections.push(
        ['Evidence & review', aside.children[1]],
        ['Editorial assessment', aside.children[2]],
      );
  }
  if (
    !writer &&
    !['source_form', 'asset_form', 'sitesettings_form', 'tag_form'].includes(form.id)
  )
    return;
  for (const field of fields) {
    if (!field.querySelector('.form-row:not([hidden])')) {
      field.hidden = true;
      continue;
    }
    const heading = field.querySelector('h2');
    if (!heading) continue;
    let label = heading.textContent.trim();
    if (writer)
      label =
        {
          Identity: 'Article details',
          Content:
            'Markdown reference, media & ' +
            (form.id === 'post_form' ? 'abstract' : 'display'),
          Publishing: 'Schedule, expiration & placement',
          'Editorial notes': 'Completion & corrections',
        }[label] || label;
    let target = field;
    if (
      !field.querySelector(':scope > details') &&
      (writer || (form.id === 'asset_form' && fields.indexOf(field) > 2))
    ) {
      target = disclose(field, label);
      heading.hidden = true;
    }
    sections.push([label, target]);
  }
  for (const inline of form.querySelectorAll(':scope > div > .inline-group')) {
    const heading = inline.querySelector('h2');
    if (!heading) continue;
    const label = heading.textContent.trim();
    let target = inline;
    if (
      !inline.querySelector(
        ':scope > fieldset > details > summary, :scope > .tabular > fieldset > details > summary',
      ) &&
      form.id !== 'source_form'
    ) {
      target = disclose(inline, label);
      heading.hidden = true;
    }
    sections.push([label, target]);
  }
  if (sections.length) {
    const jump = make('select', 'desk-jump');
    jump.setAttribute('aria-label', 'Jump to section');
    jump.add(new Option('Sections', ''));
    sections.forEach(([label], i) => jump.add(new Option(label, i)));
    jump.addEventListener('change', () => {
      const target = sections[jump.value]?.[1];
      if (target) {
        const child = target.querySelector(
          ':scope > details, :scope > fieldset > details, :scope > .tabular > fieldset > details',
        );
        reveal(child || target);
      }
      jump.value = '';
    });
    if (writer) actions.querySelector('.submit-row').prepend(jump);
    else fields[0]?.before(jump);
  }
  for (const err of form.querySelectorAll('.errorlist,.errors')) {
    for (let node = err.parentElement; node; node = node.parentElement)
      if (node.tagName === 'DETAILS') node.open = true;
  }
})();
