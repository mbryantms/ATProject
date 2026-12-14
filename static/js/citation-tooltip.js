/**
 * Citation tooltip and scroll-to-reference behavior.
 *
 * Hover or focus to preview. Touch taps toggle the preview. The original
 * anchor still works with a mouse, Enter, modified clicks and no JavaScript.
 *
 * Uses @floating-ui/dom for positioning (same library as the existing tooltip system).
 */

import './reduced-motion-scroll.js';
import {
  autoUpdate,
  computePosition,
  flip,
  offset,
  shift,
  size,
} from '@floating-ui/dom';

// Archive links also occur in HTML cached before PDF previews were added.
function addPdfDownloads() {
  for (const preview of document.querySelectorAll('a.reference-file-link[href]')) {
    if (
      preview.origin !== location.origin ||
      !/\/library\/files\/\d+\.pdf$/.test(preview.pathname)
    )
      continue;
    const url = new URL(preview.href);
    const size = preview.dataset.fileSize;
    const suffix = size ? ' · ' + size : '';
    preview.title = 'Open PDF in a new tab' + suffix;
    preview.setAttribute(
      'aria-label',
      preview.textContent.trim() + ' — ' + preview.title,
    );
    preview.removeAttribute('data-link-icon');
    preview.removeAttribute('data-link-icon-type');
    const download = document.createElement('a');
    url.searchParams.set('download', '1');
    download.href = url.href;
    download.className = 'reference-download';
    download.title = 'Download PDF' + suffix;
    download.setAttribute('aria-label', download.title);
    download.innerHTML =
      '<svg aria-hidden="true" viewBox="0 0 24 24"><path d="M12 3v12m-5-5 5 5 5-5M4 16v4h16v-4"/></svg>';
    const group = document.createElement('span');
    group.className = 'reference-pdf';
    preview.replaceWith(group);
    group.append(preview, download);
  }
}

document.addEventListener('DOMContentLoaded', function () {
  addPdfDownloads();
  // Single shared tooltip element
  let tooltip = null;
  let activeCleanup = null;
  let showTimeout = null;
  let hideTimeout = null;
  let active = null;
  let pinned = false;
  let restoringFocus = false;

  function getTooltip() {
    if (!tooltip) {
      tooltip = document.createElement('div');
      tooltip.className = 'citation-tooltip';
      tooltip.id = 'citation-popover';
      tooltip.setAttribute('role', 'region');
      tooltip.setAttribute('aria-label', 'Citation preview');
      tooltip.addEventListener('pointerenter', cancelHide);
      tooltip.addEventListener('pointerleave', scheduleHide);
      tooltip.addEventListener('focusout', scheduleHide);
      tooltip.addEventListener('click', (event) => {
        const link = event.target.closest('.citation-bibliography');
        if (!link) return;
        highlightEntry(link.hash.slice(1));
        hideTooltip();
      });
      document.body.appendChild(tooltip);
    }
    return tooltip;
  }

  function cancelHide() {
    clearTimeout(hideTimeout);
  }

  function scheduleHide() {
    clearTimeout(showTimeout);
    cancelHide();
    hideTimeout = setTimeout(() => {
      if (
        !pinned &&
        !tooltip?.matches(':hover, :focus-within') &&
        !active?.matches(':hover, :focus-visible')
      )
        hideTooltip();
    }, 220);
  }

  function showTooltipFor(citation, pin = false) {
    hideTooltip();
    const tip = getTooltip();
    tip.replaceChildren();
    tip.scrollTop = 0;
    const entries = citation.dataset.citationKeys
      .trim()
      .split(/\s+/)
      .map((key) => document.getElementById('ref-' + key))
      .filter(Boolean);
    for (const [index, entry] of entries.entries()) {
      const ref = entry.querySelector('.reference-text');
      const row = document.createElement('div');
      row.className = 'csl-entry';
      if (ref) {
        const cloned = ref.cloneNode(true);
        cloned.removeAttribute('id');
        cloned.querySelectorAll('[id]').forEach((el) => el.removeAttribute('id'));
        row.append(cloned);
      } else {
        row.textContent = citation.textContent;
      }
      const link = document.createElement('a');
      link.className = 'citation-bibliography';
      link.href = '#' + entry.id;
      link.textContent =
        entries.length > 1
          ? 'View reference ' + (index + 1) + ' in bibliography'
          : 'View in bibliography';
      row.append(link);
      tip.append(row);
    }
    if (!entries.length) return;
    pinned = pin;
    active = citation;
    citation.setAttribute('aria-expanded', 'true');
    tip.setAttribute('data-show', '');
    tip.style.visibility = 'hidden';
    let version = 0;
    activeCleanup = autoUpdate(citation, tip, async () => {
      const current = ++version;
      const { x, y } = await computePosition(citation, tip, {
        strategy: 'fixed',
        placement: 'top',
        middleware: [
          offset(8),
          flip({ padding: 10 }),
          shift({ padding: 10 }),
          size({
            padding: 10,
            apply({ availableWidth, availableHeight }) {
              if (active !== citation || current !== version) return;
              tip.style.maxWidth = Math.min(availableWidth, 400) + 'px';
              tip.style.maxHeight = Math.max(0, availableHeight) + 'px';
            },
          }),
        ],
      });
      if (active === citation && current === version)
        Object.assign(tip.style, {
          left: x + 'px',
          top: y + 'px',
          visibility: 'visible',
        });
    });
  }

  function hideTooltip() {
    cancelHide();
    clearTimeout(showTimeout);
    activeCleanup?.();
    activeCleanup = null;
    active?.setAttribute('aria-expanded', 'false');
    active = null;
    pinned = false;
    tooltip?.removeAttribute('data-show');
  }

  // Highlight a bibliography entry when scrolled to
  function highlightEntry(entryId) {
    const entry = document.getElementById(entryId);
    if (!entry) return;

    // Remove highlight from any previously highlighted entry
    document
      .querySelectorAll('.reference-highlight')
      .forEach((el) => el.classList.remove('reference-highlight'));

    entry.classList.add('reference-highlight');

    // Remove highlight after animation
    setTimeout(() => {
      entry.classList.remove('reference-highlight');
    }, 2000);
  }

  let occurrence = 0;
  for (const citation of document.querySelectorAll('a.citation[data-citation-keys]')) {
    occurrence++;
    if (!citation.id) citation.id = 'cite-occurrence-' + occurrence;
    for (const key of citation.dataset.citationKeys.split(/\s+/)) {
      const entry = document.getElementById('ref-' + key);
      if (!entry) continue;
      const back = document.createElement('a');
      back.className = 'return-citation decorate-not';
      back.href = '#' + citation.id;
      back.textContent = '↩' + occurrence;
      back.setAttribute('aria-label', 'Return to citation ' + occurrence);
      // Keep return links next to the reference even when Copy is hidden.
      const copy = entry.querySelector('.copy-citation-button');
      if (copy) copy.before(back, ' ');
      else entry.append(' ', back);
    }
    if (!document.getElementById(citation.hash.slice(1))) continue;
    citation.setAttribute('aria-controls', getTooltip().id);
    citation.setAttribute('aria-expanded', 'false');
    let touch = false;
    // Older WebKit delivers a MouseEvent for a tap. Remember the pointer
    // that began the click on hybrid devices, without relying on screen width.
    citation.addEventListener('pointerdown', (event) => {
      touch = event.pointerType === 'touch' || event.pointerType === 'pen';
    });
    citation.addEventListener('pointercancel', () => {
      touch = false;
    });
    citation.addEventListener('pointerenter', (e) => {
      if (e.pointerType !== 'mouse' || pinned || active === citation) return;
      cancelHide();
      clearTimeout(showTimeout);
      showTimeout = setTimeout(() => showTooltipFor(citation), 120);
    });
    citation.addEventListener('pointerleave', scheduleHide);
    citation.addEventListener('focus', () => {
      if (!restoringFocus && citation.matches(':focus-visible') && active !== citation)
        showTooltipFor(citation);
    });
    citation.addEventListener('blur', scheduleHide);
    citation.addEventListener('click', (event) => {
      const tap =
        event.pointerType === 'touch' ||
        event.pointerType === 'pen' ||
        (!event.pointerType && event.detail > 0 && touch);
      touch = false;
      if (
        event.metaKey ||
        event.ctrlKey ||
        event.shiftKey ||
        event.altKey ||
        event.button !== 0
      )
        return;
      if (tap) {
        event.preventDefault();
        if (active === citation && pinned) hideTooltip();
        else showTooltipFor(citation, true);
        return;
      }
      hideTooltip();
      highlightEntry(citation.hash.slice(1));
    });
  }

  // The shared preview lives at the end of the document. Keep its links in
  // the citation's tab sequence, then resume the article at the next link.
  function closeAndRestore() {
    const citation = active;
    hideTooltip();
    restoringFocus = true;
    citation.focus({ preventScroll: true });
    restoringFocus = false;
  }

  document.addEventListener('keydown', (event) => {
    if (!active) return;
    const inPreview = tooltip.contains(document.activeElement);
    if (event.key === 'Escape') {
      if (inPreview) closeAndRestore();
      else hideTooltip();
      return;
    }
    if (event.key !== 'Tab') return;
    const links = tooltip.querySelectorAll('a[href]');
    if (!event.shiftKey && active === document.activeElement && links.length) {
      event.preventDefault();
      links[0].focus();
    } else if (inPreview && event.shiftKey && document.activeElement === links[0]) {
      event.preventDefault();
      closeAndRestore();
    } else if (
      inPreview &&
      !event.shiftKey &&
      document.activeElement === links[links.length - 1]
    ) {
      closeAndRestore();
    }
  });
  function dismissOutside(event) {
    if (active && !tooltip.contains(event.target) && !active.contains(event.target))
      hideTooltip();
  }
  document.addEventListener('pointerdown', dismissOutside);
  document.addEventListener('focusin', dismissOutside);
});

// --- Copy-reference buttons (bibliography + further reading) ---
(function () {
  function flashCopied(btn) {
    btn.classList.add('copied');
    var oldTitle = btn.getAttribute('title');
    btn.setAttribute('title', 'Copied!');
    setTimeout(function () {
      btn.classList.remove('copied');
      btn.setAttribute('title', oldTitle || 'Copy reference');
    }, 1500);
  }

  document.addEventListener('click', function (e) {
    var btn = e.target && e.target.closest && e.target.closest('.copy-citation-button');
    if (!btn) return;
    e.preventDefault();
    var entry = btn.closest('.reference-entry');
    if (!entry) return;
    var textEl = entry.querySelector('.reference-text');
    if (!textEl) return;
    var text = (textEl.textContent || '').replace(/\s+/g, ' ').trim();
    if (!text) return;
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(
        function () {
          flashCopied(btn);
        },
        function () {},
      );
    }
  });
})();
