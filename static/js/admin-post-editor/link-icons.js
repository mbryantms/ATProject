import { syntaxTree } from '@codemirror/language';
import { snippet } from '@codemirror/autocomplete';
import catalog from '../../../frontend/link-icons.json';

export const iconTopic = 'Link icons';
const entries = { ...catalog.local, ...catalog.brands, ...catalog.symbols, EPUB: '' };

export const icons = Object.entries(entries)
  .map(([key, hosts]) => {
    const name =
      catalog.labels[key] ||
      key.replaceAll('-', ' ').replace(/\b\w/g, (c) => c.toUpperCase());
    const detail = [
      hosts,
      catalog.files[key]
        ?.split(' ')
        .map((ext) => '.' + ext)
        .join(' '),
    ]
      .filter(Boolean)
      .join(' · ');
    return { key, name, detail };
  })
  .sort((a, b) => a.name.localeCompare(b.name));

export const iconItems = icons.map(({ key, name, detail }) => ({
  section: iconTopic,
  syntax: name,
  key,
  desc: detail || 'Manual use',
  haystack: [name, key, detail, 'link icon'].join(' ').toLowerCase(),
  insert: '{link-icon="' + key + '"}',
}));

// Only edit a parsed inline Markdown link. Preserve the URL, title, label,
// and any unrelated Pandoc classes or attributes.
export function selectedLink(state) {
  const { from, to } = state.selection.main;
  for (const side of [-1, 1]) {
    let node = syntaxTree(state).resolveInner(from, side);
    while (node && node.name !== 'Link') node = node.parent;
    if (
      !node ||
      to > node.to ||
      !node.getChild('URL') ||
      state.sliceDoc(node.to - 1, node.to) !== ')'
    )
      continue;
    const end = node.to;
    const attrs =
      state.sliceDoc(end, state.doc.lineAt(end).to).match(/^\{([^{}\n]*)\}/)?.[0] || '';
    return { end, attrs };
  }
  return null;
}

export function insertIcon(view, key) {
  const link = selectedLink(view.state);
  const attribute =
    key === 'auto' ? '' : key === 'off' ? '.icon-not' : 'link-icon="' + key + '"';
  if (link) {
    const { end, attrs } = link;
    const tokens = attrs.slice(1, -1).match(/(?:[^\s"']+|"[^"]*"|'[^']*')+/g) || [];
    const other = tokens.filter(
      (t) => t !== '.icon-not' && !/^(?:data-)?link-icon(?:-type)?=/.test(t),
    );
    if (attribute) other.push(attribute);
    const insert = other.length ? '{' + other.join(' ') + '}' : '';
    view.dispatch({
      changes: { from: end, to: end + attrs.length, insert },
      selection: { anchor: end - 1 },
      scrollIntoView: true,
    });
    return;
  }
  const { from, to } = view.state.selection.main;
  const text = view.state.sliceDoc(from, to);
  if (text && !/[\n[\]]/.test(text)) {
    const url = 'https://';
    const insert = '[' + text + '](' + url + '){' + attribute + '}';
    const anchor = from + text.length + 3;
    view.dispatch({
      changes: { from, to, insert },
      selection: { anchor, head: anchor + url.length },
      scrollIntoView: true,
    });
    return;
  }
  snippet('[${1:text}](${2:https://}){' + attribute + '}')(view, null, to, to);
}
