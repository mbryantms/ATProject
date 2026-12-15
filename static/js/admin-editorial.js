// The Django form remains the authority for explicit saves and publication.
(() => {
  const recovery = document.querySelector('.desk-recovery');
  if (!recovery) return;
  const form = recovery.closest('form');
  // Only explicit confirmation creates a submitter. Enter in an unrelated
  // input must always select an ordinary save, including within hidden tabs.
  form.querySelector('[data-confirm-discard]')?.addEventListener('click', () => {
    if (
      !window.confirm(
        'Discard the saved shared working copy for every editor? The latest discarded copy can be recovered. Unsaved edits will be lost.',
      )
    )
      return;
    const submit = document.createElement('button');
    submit.type = 'submit';
    submit.name = '_discard_copy';
    submit.value = '1';
    submit.hidden = true;
    form.append(submit);
    form.requestSubmit(submit);
    // A pending private autosave may need to resubmit with this same button.
    if (!pending) submit.remove();
    else pending.finally(() => submit.remove());
  });
  const field = (name) => form.elements.namedItem(name);
  const post = form.id === 'post_form';
  const body = field(post ? 'content_markdown' : 'content');
  document.addEventListener('studio:stage-asset', (event) => {
    const asset = event.detail;
    const prefix = post ? 'post_assets' : 'page_assets';
    const group = form.querySelector('#' + prefix + '-group');
    const selectors = () => [
      ...(group?.querySelectorAll(
        '.inline-related:not(.empty-form) select[name$="-asset"]',
      ) || []),
    ];
    if (selectors().some((select) => select.value === String(asset.asset_id))) return;
    let select = selectors().find(
      (el) =>
        !el.value &&
        !el.closest('.inline-related').querySelector('input[name$="-id"]')?.value,
    );
    if (
      !select &&
      group &&
      Number(field(prefix + '-TOTAL_FORMS').value) <
        Number(field(prefix + '-MAX_NUM_FORMS').value)
    ) {
      group.querySelector('.add-row a')?.click();
      select = selectors().find((el) => !el.value);
    }
    if (!select) {
      event.preventDefault();
      window.alert(
        'The media is in the library, but the attachment could not be staged. Check inline permissions and attachment limits.',
      );
      return;
    }
    select.add(new Option(asset.title || asset.key, asset.asset_id, true, true));
    window.django?.jQuery(select).trigger('change.select2');
    select.dispatchEvent(new Event('change', { bubbles: true }));
  });
  const status = recovery.querySelector('.desk-autosave');
  const prompt = recovery.querySelector('.desk-recover-prompt');
  const token = field('_recovery_version');
  let paused =
    recovery.hasAttribute('data-paused') ||
    Boolean(prompt) ||
    !field('csrfmiddlewaretoken');
  if (!field('csrfmiddlewaretoken'))
    status.textContent = 'Offline sample · recovery disabled';
  let changed = false;
  let pending, delay, limit;
  const pause = () => {
    clearTimeout(delay);
    clearTimeout(limit);
    limit = null;
  };
  async function send(discard) {
    const data = discard ? new FormData() : new FormData(form);
    // Uploads have their own endpoint. Never autosave files or dialog data.
    for (const [key, value] of [...data]) {
      if (value instanceof File || key.includes('__prefix__')) data.delete(key);
    }
    data.set('_recovery_object', recovery.dataset.object);
    if (discard) {
      data.set('_forget', '1');
      data.set('_recovery_version', prompt.dataset.token);
    }
    try {
      const response = await fetch(recovery.dataset.url, {
        method: 'POST',
        body: data,
        headers: { 'X-CSRFToken': field('csrfmiddlewaretoken').value },
        credentials: 'same-origin',
      });
      if (response.status === 409) {
        paused = true;
        status.textContent =
          'Recovery paused · another version exists. Copy edits before reloading.';
        return;
      }
      if (!response.ok) throw new Error();
      const result = await response.json();
      if (typeof result.version !== 'string') throw new Error();
      token.value = result.version;
      if (discard) {
        prompt.remove();
        paused = false;
      }
      status.textContent = discard
        ? 'Recovery discarded'
        : 'Private recovery saved · ' +
          new Date().toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' });
    } catch {
      status.textContent = 'Recovery unavailable · save manually';
      if (!discard) changed = true;
    }
  }
  function schedule() {
    if (paused || !changed) return;
    clearTimeout(delay);
    delay = setTimeout(flush, 2200);
    limit ||= setTimeout(flush, 15000);
  }
  function flush() {
    pause();
    if (!changed || paused || pending) return;
    if (Number(body.dataset.uploading) > 0) {
      schedule();
      return;
    }
    changed = false;
    pending = send(false).finally(() => {
      pending = null;
      schedule();
    });
  }
  prompt?.querySelector('[data-forget]').addEventListener('click', () => {
    if (
      !pending &&
      window.confirm(
        'Delete this private recovery? The saved version will stay unchanged.',
      )
    ) {
      pending = send(true).finally(() => {
        pending = null;
        schedule();
      });
    }
  });
  form.addEventListener('desk:edited', () => {
    changed = true;
    if (!paused && !pending) status.textContent = 'Private recovery pending';
    schedule();
    update();
  });
  document.addEventListener('visibilitychange', () => {
    if (document.hidden) flush();
  });
  // Wait for the current token before submitting so the successful save clears
  // only this tab's snapshot. Preserve the original submit button and its intent.
  form.addEventListener(
    'submit',
    (event) => {
      if (!pending) return;
      event.preventDefault();
      event.stopImmediatePropagation();
      const submitter = event.submitter;
      pending.then(() => form.requestSubmit(submitter || undefined));
    },
    true,
  );
  form.addEventListener('submit', (event) => {
    queueMicrotask(() => {
      if (!event.defaultPrevented) {
        pause();
        changed = false;
      }
    });
  });

  const checklist = document.createElement('details');
  checklist.className = 'desk-checklist';
  const label = document.createElement('summary');
  const issues = document.createElement('div');
  checklist.append(label, issues);
  let lint;
  function jump(target, diagnostic) {
    form.dispatchEvent(new CustomEvent('studio:reveal', { detail: target }));
    const slot = target.closest('[data-widget]');
    if (slot?.querySelector('[data-studio-control]'))
      target = slot.querySelector('[data-studio-control]');
    for (let node = target; node; node = node.parentElement) {
      if (node.tagName === 'DETAILS') node.open = true;
    }
    const view = window.__atpMarkdownEditorView;
    if (target === body && view) {
      view.focus();
      if (diagnostic && lint?.content === body.value) {
        view.dispatch({
          selection: { anchor: diagnostic.from, head: diagnostic.to },
          scrollIntoView: true,
        });
      } else view.dom.scrollIntoView({ block: 'center' });
      return;
    }
    const control = target.classList.contains('select2-hidden-accessible')
      ? target.parentElement.querySelector('.select2-selection') || target
      : target;
    control.scrollIntoView({ block: 'center' });
    control.focus({ preventScroll: true });
  }
  function update() {
    const rows = [];
    const add = (target, message, diagnostic) => {
      if (
        !target ||
        rows.some(
          (x) =>
            x.target === target &&
            x.message === message &&
            x.diagnostic?.from === diagnostic?.from,
        )
      )
        return;
      rows.push({ target, message, diagnostic });
    };
    const value = (name) => field(name)?.value.trim() || '';
    if (post) {
      if (!value('title')) add(field('title'), 'Add a title');
      if (!value('author')) add(field('author'), 'Choose an author');
      if (!body.value.trim()) add(body, 'Write the article body');
      if (field('research_review')?.checked && !value('evidence_note'))
        add(field('evidence_note'), 'Describe evidence and limitations');
      const scheduled = value('status') === 'scheduled';
      if (scheduled && form.querySelector('.desk-actions').dataset.scheduled !== 'yes')
        add(field('status'), 'Scheduling is disabled');
      for (const prefix of ['published_at', 'expire_at']) {
        const date = value(prefix + '_0'),
          time = value(prefix + '_1');
        if (!date && !time && !(scheduled && prefix === 'published_at')) continue;
        if (!date || !time)
          add(
            field(prefix + (date ? '_1' : '_0')),
            prefix === 'expire_at'
              ? 'Complete the expiration date and time'
              : 'Complete the publication date and time',
          );
      }
      const dateTime = (prefix) =>
        Date.parse(value(prefix + '_0') + 'T' + value(prefix + '_1'));
      if (dateTime('expire_at') <= dateTime('published_at'))
        add(field('expire_at_0'), 'Expiration must follow publication');
    } else if (!value('slug')) add(field('slug'), 'Set the page URL');
    if (Number(body.dataset.uploading) > 0) add(body, 'Wait for media uploads');
    for (const error of form.querySelectorAll('.errorlist li')) {
      const row = error.closest('[data-widget],.fieldBox,.form-row,td,tr');
      add(
        row?.querySelector('input:not([type=hidden]),select,textarea') || error,
        error.textContent.trim(),
      );
    }
    const checking = body.value && lint?.content !== body.value;
    if (!checking && body.value) {
      if (!lint.diagnostics) add(body, 'Markdown check unavailable · edit to retry');
      for (const item of lint.diagnostics || []) {
        const required =
          field('research_review')?.checked &&
          ['asset', 'citation', 'alt', 'fence'].includes(item.kind);
        add(body, (required ? 'Required · ' : '') + item.message, item);
      }
    }
    label.textContent =
      'Publication checks · ' + (rows.length || (checking ? 'Checking…' : 'Clear'));
    issues.replaceChildren();
    for (const row of rows) {
      const button = document.createElement('button');
      button.type = 'button';
      button.textContent = row.message;
      button.addEventListener('click', () => jump(row.target, row.diagnostic));
      issues.append(button);
    }
    const message = document.createElement('p');
    message.textContent = checking
      ? 'Checking Markdown…'
      : 'Django validates all fields on save. Review the preview before publishing.';
    issues.append(message);
  }
  document.addEventListener('desk:lint', (event) => {
    lint = event.detail;
    update();
  });
  window.addEventListener('load', () => {
    const studio = form.querySelector('#studio-root');
    if (
      !studio?.querySelector('[data-checks]') &&
      !form.classList.contains('desk-bound')
    )
      return;
    const note = form.querySelector('.desk-revision-note');
    const writing = form.querySelector('.desk-writing');
    if (studio?.querySelector('[data-checks]')) {
      studio.querySelector('[data-checks]').append(checklist);
      studio.querySelector('[data-recovery]').append(status);
      checklist.open = true;
    } else {
      if (note) writing.append(note);
      form.querySelector('.desk-panel').append(checklist);
      form.querySelector('.desk-stats').append(status);
    }
    new MutationObserver(update).observe(body, {
      attributes: true,
      attributeFilter: ['data-uploading'],
    });
    update();
    if (form.querySelector('.errorlist li')) checklist.open = true;
  });
})();
