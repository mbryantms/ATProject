/**
 * CM6 linter source backed by the admin's lint-content endpoint.
 *
 * The server returns `{diagnostics: [{from, to, severity, message}]}`
 * with absolute offsets into the submitted text, which maps directly to
 * `@codemirror/lint`'s Diagnostic shape.
 */

function getCookie(name) {
  const cookies = document.cookie ? document.cookie.split('; ') : [];
  for (const c of cookies) {
    const [k, ...rest] = c.split('=');
    if (k === name) return decodeURIComponent(rest.join('='));
  }
  return '';
}

export function makeLintSource(url, getOwnerId, getOwnerType) {
  let latest = 0;
  return async (view) => {
    const run = ++latest;
    const content = view.state.doc.toString();
    const report = (diagnostics) => {
      if (run === latest && view.state.doc.toString() === content) {
        view.dom.dispatchEvent(
          new CustomEvent('desk:lint', {
            bubbles: true,
            detail: { content, diagnostics },
          }),
        );
      }
      return diagnostics || [];
    };
    if (!content) return report([]);

    const form = new FormData();
    form.append('content', content);
    const host = view.dom.closest('form');
    if (host)
      for (const [key, value] of new FormData(host)) {
        if (/^(post|page)_assets-/.test(key) && !key.includes('__prefix__'))
          form.append(key, value);
      }
    const ownerId = getOwnerId && getOwnerId();
    const ownerType = getOwnerType && getOwnerType();
    if (ownerId) form.append('object_id', ownerId);
    if (ownerType) form.append('owner_type', ownerType);

    try {
      const res = await fetch(url, {
        method: 'POST',
        headers: { 'X-CSRFToken': getCookie('csrftoken') },
        body: form,
        credentials: 'same-origin',
      });
      if (!res.ok) return report(null);
      const data = await res.json();
      // Python counts code points. CodeMirror addresses UTF-16 code units.
      const items = data.diagnostics || [];
      const offsets = new Map();
      if (items.length) {
        let index = 0,
          units = 0;
        const points = [...new Set(items.flatMap((d) => [d.from, d.to]))].sort(
          (a, b) => a - b,
        );
        for (const point of points) {
          while (index < point && units < content.length) {
            units += content.codePointAt(units) > 65535 ? 2 : 1;
            index++;
          }
          offsets.set(point, units);
        }
      }
      return report(
        items.map((d) => ({
          kind: d.kind,
          from: offsets.get(d.from),
          to: offsets.get(d.to),
          severity: d.severity || 'warning',
          message: d.message || '',
        })),
      );
    } catch {
      return report(null);
    }
  };
}
