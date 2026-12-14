"""Link icons must describe the destination, including in saved HTML."""

from bs4 import BeautifulSoup
from django.test import SimpleTestCase, TestCase, override_settings

from engine.markdown.postprocessors.link_decorator import (
    _CATALOG,
    _get_domain_icon,
    link_decorator,
)
from engine.markdown.renderer import render_markdown


def decorate(href, content="Read", attrs=""):
    html = link_decorator(f'<a href="{href}" {attrs}>{content}</a>', {})
    return BeautifulSoup(html, "html.parser").a


@override_settings(ALLOWED_HOSTS=["architextual.net", ".local.test"])
class LinkIconTests(SimpleTestCase):
    def test_catalog_has_no_collisions_and_every_rule_resolves(self):
        icons, targets, extensions = set(), set(), set()
        for group in ("local", "brands", "symbols"):
            for name, hosts in _CATALOG[group].items():
                self.assertNotIn(name, icons)
                icons.add(name)
                for target in hosts.split():
                    self.assertRegex(target, r"^[a-z0-9.-]+\.[a-z]+(/[a-z-]+)?$")
                    self.assertNotIn(target, targets)
                    targets.add(target)
                    host, _, path = target.partition("/")
                    self.assertEqual(_get_domain_icon(host, "/" + path), name, target)
        for name, suffixes in _CATALOG["files"].items():
            self.assertIn(name, icons | {"EPUB"})
            for suffix in suffixes.split():
                self.assertNotIn(suffix, extensions)
                extensions.add(suffix)
                self.assertEqual(
                    decorate(f"/document.{suffix}")["data-link-icon"], name
                )

    def test_match_complete_labels_and_prefer_the_most_specific_target(self):
        for url, expected in {
            "HTTPS://M.YouTube.Com.:443/watch?v=1": "youtube",
            "https://youtu.be/xyz": "youtube",
            "//music.youtube.com/watch?v=1": "youtubemusic",
            "https://en.wikipedia.org/wiki/Books": "wikipedia",
            "https://x.com/name": "x",
            "https://vox.com/story": "newspaper",
            "https://doi.org/10.1000/example": "doi",
            "https://pubmed.ncbi.nlm.nih.gov/123/": "pubmed",
            "https://scholar.google.com/search?q=paper.pdf": "google-scholar",
            "https://docs.google.com/spreadsheets/d/1": "googlesheets",
            "https://docs.google.com/spreadsheets-extra": "googledocs",
            "https://github.com/example/test.PDF?download=1#page=3": "pdf",
            "/downloads/paper.avif": "image",
        }.items():
            with self.subTest(url=url):
                link = decorate(url)
                self.assertEqual(link["data-link-icon"], expected)
                self.assertEqual(link["data-link-icon-type"], "svg")
                self.assertEqual(link["href"], url)

    def test_unknown_or_misleading_urls_do_not_get_logos(self):
        for url in (
            "https://notgithub.com/",
            "https://example.org/?next=https://github.com/",
            "https://youtube.com.example.org/",
            "https://youtube.com@elsewhere.org/",
            "https://box.com/",
            "https://example.org/",
            "mailto:reader@youtube.com",
            "ftp://github.com/file.pdf",
            "#notes",
            "https://[broken",
        ):
            self.assertNotIn("data-link-icon", decorate(url).attrs, url)

    def test_external_attributes_are_independent_of_icons(self):
        link = decorate("//github.com/site", attrs='class="icon-not" rel="nofollow"')
        self.assertNotIn("data-link-icon", link.attrs)
        self.assertEqual(link["target"], "_blank")
        self.assertIn("external-link", link["class"])
        self.assertCountEqual(link["rel"], ["nofollow", "noopener", "noreferrer"])
        self.assertEqual(link_decorator(str(link), {}), str(link))
        for url in [
            "/posts/foo/",
            "https://architextual.net/test",
            "https://www.local.test/test",
        ]:
            self.assertNotIn("target", decorate(url).attrs, url)
        self.assertNotIn(
            "data-link-icon", decorate("https://youtu.be/1", '<img src="a">').attrs
        )

    def test_legacy_manual_icons_are_preserved(self):
        attrs = 'data-link-icon="≈" data-link-icon-type="text"'
        self.assertEqual(
            decorate("https://github.com/", attrs=attrs)["data-link-icon"], "≈"
        )


class MarkdownIconTests(TestCase):
    def test_auto_manual_and_suppressed_icons_survive_pandoc(self):
        rendered = render_markdown(
            '[Video](https://youtu.be/123) [Article](https://example.org){link-icon="book-open"} '
            "[Plain](https://www.youtube.com/){.icon-not} "
            '[Unknown](https://doi.org/abc){link-icon="not-a-real-icon"}'
        )
        links = BeautifulSoup(rendered, "html.parser").find_all("a")
        self.assertEqual(
            [a.get("data-link-icon") for a in links],
            ["youtube", "book-open", None, "doi"],
        )
        self.assertEqual(
            [a.get("data-link-icon-type") for a in links], ["svg", "svg", None, "svg"]
        )

    def test_catalog_is_a_complete_non_scripted_reference(self):
        from engine.markdown.postprocessors.link_decorator import catalog_entries

        block = "::: {.link-icon-catalog}\n:::"
        html = render_markdown(f"## Examples\n\n{block}\n\n{block}")
        page = BeautifulSoup(html, "html.parser")
        self.assertEqual(len(page.select("[data-icon-catalog]")), 1)
        self.assertCountEqual(
            [item["data-link-icon"] for item in page.select(".icon-specimen")],
            [item["key"] for item in catalog_entries()],
        )
        self.assertIn("youtu.be", page.text)
        self.assertIn(".csv", page.text)
        self.assertNotIn("<script", html)
        self.assertNotIn("data-icon-catalog", render_markdown(f"```\n{block}\n```"))
        self.assertNotIn(
            "data-icon-catalog", render_markdown(block, {"is_abstract": True})
        )
        prose = render_markdown("::: {.link-icon-catalog}\nKeep me\n:::")
        self.assertIn("Keep me", BeautifulSoup(prose, "html.parser").get_text())
