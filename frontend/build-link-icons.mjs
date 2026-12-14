// PostCSS expands @link-icons in both base.css and the standalone stylesheet.
// Only referenced assets enter the existing CSS dist directory and Docker image.
import { copyFileSync, existsSync, mkdirSync, readFileSync } from 'node:fs';
import { resolve } from 'node:path';

export default {
  postcssPlugin: 'link-icons',
  Once(root, { result }) {
    root.walkAtRules('link-icons', (rule) => {
      const file = resolve('frontend/link-icons.json');
      result.messages.push({ type: 'dependency', plugin: 'link-icons', file });
      const catalog = JSON.parse(readFileSync(file, 'utf8'));
      const output = 'static/css/dist/link-icons';
      mkdirSync(output, { recursive: true });
      const sources = {
        local: 'static/img/icon',
        brands: 'node_modules/simple-icons/icons',
        symbols: 'node_modules/lucide-static/icons',
      };
      for (const [group, directory] of Object.entries(sources)) {
        for (const name of Object.keys(catalog[group])) {
          if (!/^[a-z0-9-]+$/.test(name)) throw rule.error('Invalid icon name');
          const source = directory + '/' + name + '.svg';
          const asset = group === 'local' ? source : output + '/' + name + '.svg';
          if (!existsSync(source)) throw rule.error('Missing link icon ' + source);
          if (asset !== source) copyFileSync(source, asset);
          rule.before({
            selector: '[data-link-icon="' + name + '"]',
            nodes: [{ prop: '--link-icon-url', value: 'url("/' + asset + '")' }],
          });
        }
      }
      rule.remove();
    });
  },
};
