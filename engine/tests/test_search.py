from datetime import datetime, timedelta, timezone

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone as tz

from engine.models import (
    Category,
    Page,
    Post,
    Series,
    Source,
    Tag,
    TagAlias,
)
from engine.search.passages import extract_document, highlight
from engine.search.service import build_search_results as search
from engine.tasks import update_post_derived_content


class ResearchSearchTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        u, _ = get_user_model().objects.get_or_create(
            username="editor", defaults=dict(first_name="Matthew", last_name="Bryant")
        )
        series, _ = Series.objects.get_or_create(title="Lorem Ipsum")
        cat, _ = Category.objects.get_or_create(name="Administrative")
        tag, _ = Tag.objects.get_or_create(name="Markup")
        TagAlias.objects.get_or_create(tag=tag, alias="Typesetting")
        for key, title, name, year, venue, doi in [
            (
                "vaswani2023attention",
                "Attention Is All You Need: A Retrospective",
                "Vaswani",
                2023,
                "",
                "",
            ),
            (
                "chen2024neural",
                "The Neural Basis of Decision Making Under Uncertainty",
                "Chen",
                2024,
                "Nature Neuroscience",
                "10.1038/s41593-024-01632-4",
            ),
            (
                "spiegelhalter1994bayesian",
                "Bayesian methods",
                "Spiegelhalter",
                1994,
                "",
                "",
            ),
            ("meadows2008thinking", "Thinking in Systems", "Meadows", 2008, "", ""),
        ]:
            Source.objects.get_or_create(
                citation_key=key,
                defaults=dict(
                    title=title,
                    authors=[
                        dict(family=name, given="Ashish" if name == "Vaswani" else "A.")
                    ],
                    issued_date={"date-parts": [[year]]},
                    container_title=venue,
                    doi=doi,
                    source_type="article-journal" if venue else "book",
                ),
            )
        for i, (title, body) in enumerate(
            [
                (
                    "Inline Markup",
                    "## Inline formatting tests\n\nInline *italics* then **bold** and small caps.\n\n### Accents\n\nDépôt Légal and accented characters.\n\n### Line breaks\n\nA demonstration of inline markup.",
                ),
                (
                    "Dropcaps",
                    "## Letter forms\n\nThis paragraph has no markup of its own. Its initial comes from the post’s Dropcap setting.\n\n## Examples\n\nAn illustrated initial.",
                ),
                (
                    "Citations",
                    "## Inline citations\n\nEarly work [@meadows2008thinking; @spiegelhalter1994bayesian].\n\n### Figure references\n\nThe attention heatmap shows how the model allocates resources across tokens [@vaswani2023attention, fig. 2].\n\n### Further examples\n\nFollow the source to see another occurrence [@vaswani2023attention; @chen2024neural].",
                ),
            ]
        ):
            p, _ = Post.objects.get_or_create(
                title="Lorem Ipsum " + title,
                defaults=dict(
                    author=u,
                    series=series,
                    content_markdown=body,
                    status="published",
                    published_at=datetime(
                        2025 if i == 0 else 2026, 9 - i, 12, tzinfo=timezone.utc
                    ),
                    completion_status="finished" if i == 1 else "in_progress",
                ),
            )
            p.tags.add(tag)
            p.categories.add(cat)
            update_post_derived_content.run(p.pk)
        Page.objects.get_or_create(
            slug="about",
            defaults=dict(title="About Architextual", content="A typography journal."),
        )

        cls.citing = p

    def test_relevance_benchmark(self):
        markup = "Lorem Ipsum Inline Markup"
        drop = "Lorem Ipsum Dropcaps"
        vaswani = "vaswani2023attention"
        chen = "chen2024neural"
        for expected, terms in [
            (
                markup,
                ["markup", '"inline markup"', 'title:"Inline Markup"', "inline markpu"],
            ),
            (drop, ["dropcaps", "drop caps", "dropcap", "dropcps"]),
            (
                vaswani,
                ["Vaswani", "@" + vaswani, vaswani, '"Attention Is All You Need"'],
            ),
            (
                chen,
                [
                    "10.1038/s41593-024-01632-4",
                    "https://doi.org/10.1038/s41593-024-01632-4",
                    "Nature Neuroscience",
                    "@" + chen,
                ],
            ),
            ("spiegelhalter1994bayesian", ["Bayesian"]),
            ("meadows2008thinking", ["Meadows"]),
            (self.citing.title, ["figure references"]),
            (markup, ['"Dépôt Légal"']),
        ]:
            for term in terms:
                with self.subTest(term=term):
                    data = search(term)
                    self.assertIn(
                        expected,
                        [
                            row.get("citation_key", row["title"])
                            for row in data["items"][:3]
                        ],
                    )
                    if term.startswith(("@", "10.", "https:")) or term in (
                        vaswani,
                        "markup",
                    ):
                        self.assertEqual(
                            data["items"][0].get(
                                "citation_key", data["items"][0]["title"]
                            ),
                            expected,
                        )
        self.assertEqual(search("inline markpu")["did_you_mean"], markup)
        self.assertEqual(
            search("markup", sort="date-newest")["items"][0]["title"], drop
        )

    def test_filters_and_aliases(self):
        co = get_user_model().objects.create(
            username="writer", first_name="Ada", last_name="Lovelace"
        )
        self.citing.co_authors.add(co)
        update_post_derived_content.run(self.citing.pk)
        self.assertEqual(search('author:"Ada Lovelace"')["total"], 1)
        self.assertEqual(
            search(
                'author:"Matthew Bryant" tag:Typesetting series:"Lorem Ipsum" category:Administrative'
            )["total"],
            3,
        )
        self.assertTrue(search("tag:missing")["unknown_tag"])
        self.assertEqual(
            search("typesetting", quick=True)["results"]["tags"][0]["name"], "Markup"
        )
        self.assertEqual(search("lorem -markup")["total"], 1)
        self.assertEqual(search("source:Vaswani")["totals"]["all"], 1)
        self.assertEqual(search("cites:@vaswani2023attention")["total"], 1)
        self.assertEqual(
            search(
                "",
                filters={
                    "source_author": "Ashish Vaswani",
                    "source_year": 2023,
                    "min_cited": 1,
                },
            )["counts"]["sources"],
            1,
        )
        self.assertEqual(
            search("lorem", filters={"year": 2026, "completion": ["finished"]})[
                "total"
            ],
            1,
        )
        self.assertEqual(search("about")["items"][0]["url"], "/about/")

    def test_source_only_page_live_and_api(self):
        params = {"q": "Vaswani", "year": "2001"}
        for headers in ({}, {"X-Search-View": "results"}, {"X-Search-View": "quick"}):
            response = self.client.get("/search/", params, headers=headers)
            self.assertContains(response, "Attention Is All You Need")
            self.assertNotContains(response, "No matches")
            self.assertIn("no-store", response["Cache-Control"])
            if not headers:
                self.assertContains(response, 'content="noindex"')
        result = self.client.get("/api/v1/search/", params).json()
        self.assertEqual(result["total"], 0)
        self.assertEqual(result["totals"]["all"], 1)
        source = result["items"][0]
        self.assertIn("/library/source/", source["library_url"])
        self.assertEqual(len(source["citing"][0]["links"]), 2)
        self.assertContains(
            self.client.get(source["library_url"]), "#cite-occurrence-2"
        )
        for bad in (
            {"year": 99999},
            {"date_from": "2025-02-30"},
            {"q": "x" * 257},
            {"date_from": "2025-01-01", "date_to": "2024-12-31"},
        ):
            self.assertEqual(self.client.get("/api/v1/search/", bad).status_code, 400)

    def test_global_pages(self):
        all_hits = search("lorem", sort="title")
        self.assertEqual(all_hits["totals"]["all"], 4)
        for i, hit in enumerate(all_hits["items"]):
            page = search("lorem", sort="title", limit=1, offset=i)
            self.assertEqual(page["items"], [hit])
            self.assertEqual(page["has_more"], i < 3)
        fast = search("lorem", quick=True)
        self.assertFalse(fast["counts_exact"])
        self.assertFalse(fast["facets"]["tags"])
        self.assertEqual(len(search("lorem", scope="articles")["items"]), 3)

    def test_passages_and_escaping(self):
        article = search("Vaswani")["results"]["posts"][0]
        self.assertIn("#figure-references", article["passages"][0]["url"])
        self.assertIn("heatmap", article["snippet"])
        self.assertIn(
            "#accents", search('"depot legal"')["items"][0]["passages"][0]["url"]
        )
        doc = extract_document(
            '<nav>secret</nav><h2 id="demo">Title</h2><figure><figcaption>Map</figcaption></figure><p hidden>secret</p><p>Visible</p><p>{"date-parts":1}</p>'
        )
        self.assertEqual(
            [r["text"] for r in doc["passages"]], ["Title", "Map", "Visible"]
        )
        self.assertEqual(doc["passages"][1]["kind"], "Caption")
        self.assertEqual(
            highlight("Cafe\u0301 au lait", ["cafe"]), "<mark>Cafe\u0301</mark> au lait"
        )
        self.assertEqual(
            highlight("<img>Dépôt", ["depot"]), "&lt;img&gt;<mark>Dépôt</mark>"
        )
        Post.objects.filter(pk=self.citing.pk).update(render_pending=True)
        self.assertFalse(search("Vaswani")["results"]["posts"])
        self.assertFalse(
            search("Vaswani")["results"]["sources"][0]["citing"][0]["links"]
        )

    def test_visibility_applies_before_counts_and_previews(self):
        qs = Post.objects.filter(pk=self.citing.pk)
        for opts in [
            {"visibility": "unlisted"},
            {"visibility": "private"},
            {"status": "scheduled", "published_at": tz.now() + timedelta(days=1)},
            {"expire_at": tz.now() - timedelta(hours=1)},
        ]:
            with self.subTest(opts=opts):
                qs.update(**opts)
                for quick in [False, True]:
                    self.assertEqual(search("Vaswani", quick=quick)["items"], [])
                    self.assertEqual(search("lorem", quick=quick)["total"], 2)
                self.assertEqual(
                    self.client.get(
                        "/library/source/vaswani2023attention/"
                    ).status_code,
                    404,
                )
                qs.update(
                    visibility="public",
                    status="published",
                    published_at=self.citing.published_at,
                    expire_at=None,
                )
        qs.update(visibility="private")
        editor = self.citing.author
        editor.is_staff = True
        self.assertEqual(search("Vaswani", user=editor)["total"], 1)
