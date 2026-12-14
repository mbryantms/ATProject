# Link icons

In Studio, open the Markdown reference and choose **Links**. Ordinary text links receive a small icon automatically when their URL matches the catalog. The text should still say where the link goes. An icon describes the destination, without endorsing it or checking the linked page.

| What you want | Markdown |
| --- | --- |
| Automatic site icon | `[Lecture](https://youtu.be/example)` |
| File type, even on a recognized site | `[Paper](https://example.org/paper.pdf#page=4)` |
| A book on a site without its own icon | `[Book](https://example.org/title){link-icon="book-open"}` |
| A generic external link symbol | `[Read more](https://example.org){link-icon="external-link"}` |
| No icon | `[Video](https://youtu.be/example){.icon-not}` |

Other useful overrides include `newspaper`, `microscope`, `database`, `landmark`, `library-big`, `map-pin`, `presentation`, `audio` and `file-video`. Use any icon key from [the catalog](frontend/link-icons.json). Unrecognized overrides fall back to automatic selection. Unmatched destinations stay plain. A photo or other linked media already supplies its own visual cue.

## How the renderer works

After Pandoc and the citation renderer, [link_decorator.py](engine/markdown/postprocessors/link_decorator.py) sets external link behavior, then chooses one icon. Suppression wins, followed by an explicit icon, a file extension, and the most specific matching host and path. The host must match a complete name or subdomain. A query string or fragment cannot change the icon. The renderer does not fetch, expand or follow links.

The renderer writes `data-link-icon` and `data-link-icon-type`. [PostCSS](frontend/build-link-icons.mjs) builds the URL rules from the same catalog. [link-icons.css](static/css/src/link-icons.css) draws each symbol with `::after`, so the link keeps its original text. No third-party icon requests or client script are required.

## Extend the catalog

1. Add a space-separated hostname to an existing key, or add a new icon key to one group. Use lowercase names without a scheme, port, query or trailing slash. An optional first path segment distinguishes products on one host, as in `docs.google.com/spreadsheets`. Subdomains inherit the parent rule unless they have a more specific match.
2. Use `local` for an SVG under `static/img/icon/`, `brands` for a [Simple Icons](https://github.com/simple-icons/simple-icons) slug, or `symbols` for a [Lucide](https://lucide.dev/icons/) name. Use an empty string for a manual-only icon. To add extensions, list them under the icon key in `files` without leading dots. EPUB uses the existing typographic marker.
3. Check the mark at reading size in both themes. Use a category symbol when a logo is unsuitable. The [Simple Icons disclaimer](https://github.com/simple-icons/simple-icons/blob/develop/DISCLAIMER.md) and the package's `data/simple-icons.json` provide information about brand guidelines and individual licenses. Lucide's notice is in [LICENSE.txt](static/img/lucide/LICENSE.txt).
4. Run `npm ci` after dependency changes, then `npm run build:css` and `python manage.py test engine.tests.test_link_icons`. Restart Django and workers to reload the catalog. Include both the CSS and the generated SVG directory when collecting static files.
5. Preview a new render. Existing HTML already stores the old selection. Use the Studio cache regeneration action on selected posts, or inspect the scope with `python manage.py regenerate_html_cache --dry-run` and refresh one with `python manage.py regenerate_html_cache --post-slug SLUG`. Static pages render on save. Styling changes alone do not require re-rendering.

## Studio and the demonstration post

Open **Markdown help → Link icons** or use **Ctrl+/** or **Command+/** inside an inline Markdown link. Search by site name, host, icon key or extension. The picker changes the icon while preserving the label, URL, title and other classes. **Automatic** removes the override, and **No icon** adds `.icon-not`. Outside a link, choose an icon to insert a new Markdown link. Selecting ordinary words first uses them as its label. CodeMirror also suggests registered names when typing in `link-icon=""`.

Use the [Lorem Ipsum Link Icons body](posts-md/lorem-ipsum-link-icons.md) as the article content. It contains this empty fenced block on its own lines.

```markdown
::: {.link-icon-catalog}
:::
```

The first empty block in the article expands into the full reference when Markdown renders. The public site adds search, filters and copy buttons. Studio preview and script-free readers see the complete index with expandable lists. Re-render the article after catalog changes. The optional `labels` section in the catalog supplies human-readable names when the icon key has unusual capitalization or needs a clearer description.
