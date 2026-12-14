// One copy path for the library, picker, references and attachment inlines.
(() => {
  if (window.__mkClipboardBound) return;
  window.__mkClipboardBound = true;
  const cards = '.mk-asset-card[data-ref]';
  document.addEventListener('DOMContentLoaded', () => {
    document.querySelectorAll(cards).forEach((card) => {
      card.tabIndex = 0;
      card.setAttribute('role', 'button');
      card.setAttribute('aria-label', 'Copy ' + card.dataset.ref);
    });
  });
  document.addEventListener('keydown', (event) => {
    if (event.target.matches(cards) && ['Enter', ' '].includes(event.key)) {
      event.preventDefault();
      event.target.click();
    }
  });
  document.addEventListener('click', async (event) => {
    const button = event.target.closest('[data-clipboard-text],' + cards);
    if (!button) return;
    event.preventDefault();
    const text = button.dataset.clipboardText || button.dataset.ref;
    if (!text || text === '-' || button.classList.contains('mk-copied')) return;
    try {
      await navigator.clipboard.writeText(text);
    } catch {
      window.prompt('Select and copy this reference', text);
      return;
    }
    const message = document.createElement('span');
    message.setAttribute('role', 'status');
    message.textContent = 'Copied';
    const content = Array.from(button.childNodes);
    button.classList.add('mk-copied');
    if (button.matches(cards)) button.append(message);
    else button.replaceChildren(message);
    setTimeout(() => {
      button.classList.remove('mk-copied');
      button.replaceChildren(...content);
    }, 1500);
  });
})();
