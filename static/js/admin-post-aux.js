// Post admin editor auxiliary behaviors.
//
// Relocated from inline <script> blobs that engine/admin/post.py used to
// inject through readonly-field HTML. Loaded once as an external file via
// PostAdmin.Media, so it is CSP-safe (the site's nonce policy blocks inline
// event handlers and un-nonced <script>). Each block already guards against
// double-binding and delegates from document, so a single load is correct.

// --- Citation-style help popover ---
(function () {
  if (window.__mkCsHelpBound) return;
  window.__mkCsHelpBound = true;
  document.addEventListener('click', function (e) {
    if (e.target && e.target.classList.contains('mk-citestyle-help-btn')) {
      e.preventDefault();
      var p = e.target.nextElementSibling;
      var shown = p.style.display === 'block';
      document.querySelectorAll('.mk-citestyle-help-panel').forEach(function (el) {
        el.style.display = 'none';
      });
      if (!shown) {
        p.style.display = 'block';
        var r = e.target.getBoundingClientRect();
        p.style.left = window.scrollX + r.left + 'px';
        p.style.top = window.scrollY + r.bottom + 6 + 'px';
      }
    } else if (!(e.target.closest && e.target.closest('.mk-citestyle-help-panel'))) {
      document.querySelectorAll('.mk-citestyle-help-panel').forEach(function (el) {
        el.style.display = 'none';
      });
    }
  });
})();

// --- Markdown preview modal ---
(function () {
  if (window.__markdownPreviewBound) return;
  window.__markdownPreviewBound = true;

  function getCookie(name) {
    var cookies = document.cookie ? document.cookie.split('; ') : [];
    for (var i = 0; i < cookies.length; i++) {
      var parts = cookies[i].split('=');
      if (parts[0] === name) return decodeURIComponent(parts.slice(1).join('='));
    }
    return '';
  }

  function escapeHtml(s) {
    return String(s).replace(/[&<>]/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;' }[c];
    });
  }

  function openModal() {
    document.getElementById('markdown-preview-modal').showModal();
  }
  function closeModal() {
    document.getElementById('markdown-preview-modal').close();
  }

  function renderLint(items) {
    var box = document.getElementById('markdown-preview-lint');
    if (!items || !items.length) {
      box.innerHTML = '';
      return;
    }
    var html = '<div class="mk-lint-box"><strong>Review before publishing</strong><ul>';
    items.forEach(function (m) {
      html += '<li>' + escapeHtml(m) + '</li>';
    });
    html += '</ul></div>';
    box.innerHTML = html;
  }

  function setIframeDoc(doc) {
    var iframe = document.getElementById('markdown-preview-iframe');
    iframe.onload = function () {
      const preview = iframe.contentDocument;
      preview?.addEventListener('click', function (event) {
        const anchor = event.target.closest('a[href]');
        if (!anchor) return;
        event.preventDefault();
        const href = anchor.getAttribute('href');
        if (!href.startsWith('#')) return;
        let id = href.slice(1);
        try {
          id = decodeURIComponent(id);
        } catch {
          return;
        }
        const target = preview.getElementById(id);
        if (!target) return;
        for (let parent = target.parentElement; parent; parent = parent.parentElement) {
          if (parent.tagName === 'DETAILS') parent.open = true;
        }
        target.scrollIntoView({ block: 'start' });
      });
    };
    iframe.srcdoc = doc;
  }

  function errorDoc(msg) {
    return (
      '<!DOCTYPE html><html><body style="font-family:system-ui;' +
      'padding:20px;color:#b00;">' +
      escapeHtml(msg) +
      '</body></html>'
    );
  }

  function loadingDoc() {
    return (
      '<!DOCTYPE html><html><body style="font-family:system-ui;' +
      'padding:20px;color:#888;"><em>Rendering…</em></body></html>'
    );
  }

  document.addEventListener('click', function (e) {
    if (e.target && e.target.classList.contains('markdown-preview-btn')) {
      e.preventDefault();
      var wrap = e.target.closest('.markdown-preview-controls');
      var url = wrap.getAttribute('data-preview-url');
      var ownerId =
        wrap.getAttribute('data-owner-id') || wrap.getAttribute('data-post-id');
      var ownerType = wrap.getAttribute('data-owner-type') || 'post';
      var textareaId = wrap.getAttribute('data-textarea-id');
      var textarea =
        (textareaId && document.getElementById(textareaId)) ||
        document.querySelector('textarea[data-cm-markdown-editor="1"]');
      if (!textarea) {
        alert('Content textarea not found.');
        return;
      }

      setIframeDoc(loadingDoc());
      renderLint([]);
      openModal();

      var form = new FormData();
      form.append('content', textarea.value || '');
      form.append('editor_preview', '1');
      const theme = document.documentElement.dataset.theme;
      form.append(
        'theme',
        theme === 'auto'
          ? matchMedia('(prefers-color-scheme: dark)').matches
            ? 'dark'
            : 'light'
          : theme,
      );
      const values = new FormData(textarea.form);
      for (const name of [
        'title',
        'show_toc',
        'hero_image_url',
        'og_image_url',
        'first_line_caps',
        'dropcap_style',
        'subtitle',
        'description',
        'abstract',
        'evidence_note',
        'correction',
        'completion_status',
        'certainty',
        'importance',
        'language',
        'citation_style',
        'published_at_0',
        'published_at_1',
        'author',
        'co_authors',
        'series',
        'tags',
        'categories',
      ])
        for (const value of values.getAll(name)) form.append(name, value);
      for (const [key, value] of values) {
        if (/^(post|page)_assets-/.test(key) && !key.includes('__prefix__'))
          form.append(key, value);
      }
      if (ownerId) form.append('object_id', ownerId);
      if (ownerType) form.append('owner_type', ownerType);

      fetch(url, {
        method: 'POST',
        headers: { 'X-CSRFToken': getCookie('csrftoken') },
        body: form,
        credentials: 'same-origin',
      })
        .then(function (r) {
          return r.json();
        })
        .then(function (json) {
          renderLint(json.lint || []);
          if (json.ok && json.social_image) {
            const box = document.getElementById('markdown-preview-lint');
            const image = document.createElement('img');
            image.width = 128;
            image.loading = 'lazy';
            image.referrerPolicy = 'no-referrer';
            image.alt = 'Social and feed preview';
            image.src = json.social_image;
            const summary = document.createElement('summary');
            summary.textContent = 'Social and feed image';
            const details = document.createElement('details');
            details.append(summary, image);
            box.append(details);
          }
          if (json.ok) {
            setIframeDoc(json.html);
          } else {
            setIframeDoc(errorDoc(json.error || 'Preview failed.'));
          }
        })
        .catch(function (err) {
          setIframeDoc(errorDoc('Preview failed: ' + err));
        });
    }
    if (e.target && e.target.id === 'markdown-preview-close') {
      closeModal();
    }
    if (e.target && e.target.id === 'markdown-preview-modal') {
      closeModal();
    }
  });

  document.addEventListener('keydown', function (e) {
    if (e.key === 'Escape') {
      var modal = document.getElementById('markdown-preview-modal');
      if (modal?.open) closeModal();
    }
  });
})();
