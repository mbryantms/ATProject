# Search and reading interface

## Try it locally

Use a disposable PostgreSQL database and a local cache. Run the commands below from a configured Django development checkout with the Python and Node dependencies installed. Use an empty development database for the sample corpus. The fixture creates sample articles, sources, accounts and tags.

```sh
npm run build
python manage.py migrate
python manage.py test engine.tests.test_search --noinput
```

To reproduce the browser fixture on an **empty local database only**, use the test class to populate the articles. The rendering code needs the same Pandoc and citation dependencies as the Django suite.

```sh
PYTEST_CURRENT_TEST=preview python manage.py shell -c 'from engine.tests.test_search import ResearchSearchTests as Samples; Samples.setUpTestData()'
python manage.py runserver 127.0.0.1:8765
```

With Playwright and Chromium installed as in the browser CI job, run `node browser/search.cjs` from another terminal. Set `CHROMIUM` for a system installation. The script accepts only a loopback `SEARCH_TEST_URL`. It checks the modal, keyboard and touch layouts, native GET, filtering, race handling, Back, section links, highlighting and citation destinations.

## Reader behavior

- Command or Control + K opens up to five suggestions. Use the arrows and Enter, or open all results. Escape returns focus.
- Try `markup`, `"depot legal"`, `author:"Matthew Bryant"`, `tag:Typesetting`, `title:markup`, `lorem -markup`, `source:Vaswani`, `cites:vaswani2023attention` and a DOI URL. Title corrections keep the current filters.
- Article filters refine articles. Source filters refine sources. All can therefore include a source even when the article year excludes every citing article. Cited in links lead to the article's reference and individual citation occurrences. The Library keeps its own sort order.
- The desktop reading column defaults to the available article width at 1024 CSS pixels and up. Explicit width preferences persist. The wider setting stays hidden at 760 pixels and below.

## Compatibility and operations

The search page uses native GET links. Live requests send the same parameters with the `X-Search-View` header set to `results` or `quick`. The JSON API at `/api/v1/search/` retains the article-only `total` and grouped `results`. Use `totals[scope]` for the displayed group, `items` for the globally ordered page, `counts` for each result type and `truncated` to identify omitted rows. Quick previews return `counts_exact=false` and `truncated=null`. Only full responses have exhaustive totals and facets. The duration in Server-Timing measures the search service, excluding network and browser time.

For a future release, ensure PostgreSQL permits the unaccent extension in migration 0050. Apply migrations before serving the new code. Update the rendering worker as well as web. Existing rows can continue using stored vectors during rollout. Re-render cached articles once with the new renderer to add citation anchors and passages, then refresh source vectors. A full render also advances article generations and can create publication snapshots. Check the dry-run count and review the resulting history on a copy first.

```sh
python manage.py regenerate_html_cache --dry-run
python manage.py regenerate_html_cache
python manage.py shell -c 'from engine.tasks import rebuild_search_vectors; print(rebuild_search_vectors.run())'
```

Check for pending renders and compare coverage of completed, nondeleted posts with their current search documents. Review the public search page, Library exports and source links signed out, including an unlisted article and an unapproved attachment. Confirm that a withdrawn file no longer matches. Recheck query times against a representative database. The local sample is a functional benchmark only.
