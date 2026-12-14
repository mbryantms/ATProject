"""End-to-end publication contracts with synthetic data and a real SQL backend."""

from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.utils import timezone

from engine.bibliography.tasks import extract_source_file_text
from engine.models import Post, Source, SourceFile
from engine.search.service import search_sources
from engine.tasks import recover_pending_renders, update_post_derived_content


class PublishingTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = get_user_model().objects.create(username="editor")
        cls.source = Source.objects.create(
            title="River Maps",
            citation_key="ledger",
            note="privateannotations",
            doi="10.9999/maps",
        )
        cls.post = Post.objects.create(
            title="Riverside",
            author=cls.user,
            content_markdown="[@ledger, p. 42]",
            status="published",
            abstract="Survey results",
            published_at=timezone.now() - timedelta(days=2),
        )
        update_post_derived_content.run(cls.post.pk)
        cls.post.refresh_from_db()

    def test_source_only_change_reaches_reader_and_edition(self):
        self.assertIn("River Maps", self.post.content_html_cached)
        with self.captureOnCommitCallbacks(execute=True):
            self.source.title = "City Archive"
            self.source.save()
        self.post.refresh_from_db()
        self.assertIn("City Archive", self.post.content_html_cached)
        self.assertNotIn("River Maps", self.post.content_html_cached)
        self.assertIn(
            "42", str(self.post.editions.first().snapshot["evidence"]["clusters"])
        )
        self.assertFalse(self.post.render_pending)

    def test_private_file_and_notes_do_not_participate_in_public_search(self):
        f = SourceFile.objects.create(
            source=self.source,
            file=SimpleUploadedFile("private.html", b"<p>private</p>"),
            extracted_text="forbiddenphrase",
        )
        self.assertFalse(f.is_public)
        for word in ("forbiddenphrase", "privateannotations"):
            self.assertFalse(search_sources(word))
        self.assertNotContains(
            self.client.get("/library/export.json"), "privateannotations"
        )
        self.assertTrue(search_sources("10.9999/maps"))
        self.assertEqual(self.client.get(f.get_absolute_url()).status_code, 404)
        f.is_public = True
        f.save()
        self.assertTrue(search_sources("forbiddenphrase"))
        response = self.client.get(f.get_absolute_url())
        self.assertIn("attachment", response.headers["Content-Disposition"])
        self.assertEqual(b"".join(response.streaming_content), b"<p>private</p>")
        f.is_public = False
        f.save()
        self.assertFalse(search_sources("forbiddenphrase"))
        self.assertEqual(self.client.get(f.get_absolute_url()).status_code, 404)

    def test_pdf_preview_and_explicit_download_check_current_rights(self):
        data = b"%PDF-1.7\npreview test\n%%EOF"
        archive = SourceFile.objects.create(
            source=self.source,
            file=SimpleUploadedFile("river.pdf", data),
            is_public=True,
        )
        url = archive.get_absolute_url()
        for suffix, disposition, mime in (
            ("", "inline", "application/pdf"),
            ("?download=1", "attachment", "application/octet-stream"),
        ):
            response = self.client.get(url + suffix)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response["Content-Type"], mime)
            self.assertEqual(
                response["Content-Disposition"], f'{disposition}; filename="river.pdf"'
            )
            self.assertEqual(response["X-Content-Type-Options"], "nosniff")
            self.assertEqual(response["Cache-Control"], "private, no-store")
            self.assertEqual(response["X-Robots-Tag"], "noindex")
            self.assertEqual(int(response["Content-Length"]), len(data))
            self.assertEqual(b"".join(response.streaming_content), data)
        archive.is_public = False
        archive.save()
        for suffix in ("", "?download=1"):
            self.assertEqual(self.client.get(url + suffix).status_code, 404)

    def test_mislabeled_legacy_file_is_never_previewed(self):
        archive = SourceFile.objects.create(
            source=self.source,
            file=SimpleUploadedFile("old.html", b"<p>Archived page</p>"),
            is_public=True,
        )
        SourceFile.objects.filter(pk=archive.pk).update(
            original_filename="old.pdf", kind="pdf"
        )
        archive.refresh_from_db()
        response = self.client.get(archive.get_absolute_url())
        self.assertIn("attachment", response["Content-Disposition"])
        self.assertEqual(response["Content-Type"], "application/octet-stream")
        self.assertEqual(b"".join(response.streaming_content), b"<p>Archived page</p>")

    def test_same_filename_replacement_drops_stale_text(self):
        f = SourceFile.objects.create(
            source=self.source,
            file=SimpleUploadedFile("scan.html", b"<p>first</p>"),
            extracted_text="first",
            is_public=True,
        )
        old = f.sha256

        def replace(*args):
            f.file = SimpleUploadedFile("scan.html", b"<p>second</p>")
            f.save()
            return "first"

        with patch(
            "engine.bibliography.text_extraction.extract_text", side_effect=replace
        ):
            self.assertFalse(extract_source_file_text.run(f.pk)["success"])
        f.refresh_from_db()
        self.assertNotEqual(f.sha256, old)
        self.assertEqual(f.extracted_text, "")

    def test_time_boundaries_and_shared_source(self):
        url = "/api/v1/search/"
        self.assertTrue(
            self.client.get(url, {"q": "River Maps"}).json()["results"]["sources"]
        )
        now = timezone.now()
        for update in (
            {"expire_at": now},
            {"expire_at": None, "published_at": now + timedelta(days=1)},
        ):
            Post.objects.filter(pk=self.post.pk).update(**update)
            self.assertEqual(
                self.client.get(self.post.get_absolute_url()).status_code, 404
            )
            self.assertFalse(
                self.client.get(url, {"q": "River Maps"}).json()["results"]["sources"]
            )
            self.assertNotContains(self.client.get("/library/"), "River Maps")
            self.assertEqual(
                self.client.get("/library/source/ledger/").status_code, 404
            )
            self.assertNotContains(
                self.client.get("/library/export.json"), "River Maps"
            )
        other = Post.objects.create(
            title="Current",
            author=self.user,
            content_markdown="Also [@ledger].",
            status="published",
        )
        update_post_derived_content.run(other.pk)
        response = self.client.get("/library/source/ledger/")
        self.assertContains(response, "Current")
        self.assertNotContains(response, "Riverside")

    def test_dates_are_inclusive_and_preserved_during_fallback(self):
        url = "/api/v1/search/"
        day = timezone.localdate(self.post.published_at)
        response = self.client.get(
            url, {"q": "Riverside", "date_from": day, "date_to": day, "limit": -2}
        )
        self.assertEqual(response.json()["total"], 1)
        for q in ("Riverside", "Riversid"):
            self.assertEqual(
                self.client.get(
                    url, {"q": q, "date_from": day + timedelta(days=1)}
                ).json()["total"],
                0,
            )
        self.assertEqual(
            self.client.get(url, {"q": "a", "date_to": "bad"}).status_code, 400
        )
        self.assertEqual(
            self.client.get(url, {"q": "a", "year": -100}).status_code, 400
        )

    def test_only_new_generation_can_write(self):
        def edit(*args, **kwargs):
            self.post.content_markdown = "New version"
            self.post.save(update_fields=["content_markdown"])
            return "<p>Out of date</p>"

        with patch("engine.markdown.renderer.render_markdown", side_effect=edit):
            self.assertTrue(update_post_derived_content.run(self.post.pk)["superseded"])
        self.post.refresh_from_db()
        self.assertTrue(self.post.render_pending)
        self.assertNotIn("Out of date", self.post.content_html_cached)
        recover_pending_renders.run()
        self.post.refresh_from_db()
        self.assertIn("ew version", self.post.content_html_cached)
        self.assertFalse(self.post.citations.exists())

    def test_title_change_recovers_from_broker_outage(self):
        with (
            patch(
                "engine.tasks.update_post_derived_content.delay",
                side_effect=ConnectionError,
            ),
            self.captureOnCommitCallbacks(execute=True),
        ):
            self.post.title = "Geography"
            self.post.save(update_fields=["title"])
        self.post.refresh_from_db()
        self.assertTrue(self.post.render_pending)
        recover_pending_renders.run()
        self.assertTrue(
            Post.objects.filter(pk=self.post.pk, search_vector="Geography").exists()
        )

    def test_research_review_and_math(self):
        self.post.content_markdown = "[@missing]"
        self.post.research_review = True
        self.post.evidence_note = "Review notes"
        with self.assertRaises(ValidationError):
            self.post.save()
        self.post.status = "draft"
        self.post.save()
        self.post.content_markdown = "Let $x = 2$."
        self.post.status = "published"
        with self.captureOnCommitCallbacks(execute=True):
            self.post.save()
        self.assertContains(
            self.client.get(self.post.get_absolute_url()), "tex-mml-chtml.js"
        )

    def test_no_math_payload_when_unneeded(self):
        response = self.client.get(self.post.get_absolute_url())
        self.assertNotContains(response, "tex-mml-chtml.js")
        self.assertNotContains(response, "Cite this article")
        self.assertNotContains(response, "data-save")
        self.assertNotContains(response, "cite-article")
        self.assertContains(response, "Publication history")
        self.assertNotContains(self.client.get("/"), "reader-trigger")

    @override_settings(PRESIGNED_UPLOAD_API_TOKEN="fixture", PRESIGNED_UPLOAD_USER="")
    def test_bearer_without_explicit_identity_rejected(self):
        self.assertEqual(
            self.client.post(
                "/api/v1/assets/presigned-upload/", HTTP_AUTHORIZATION="Bearer fixture"
            ).status_code,
            403,
        )

    def test_ready(self):
        self.assertEqual(self.client.get("/ready/").status_code, 200)
        with patch(
            "django.core.cache.cache.get", side_effect=ConnectionError("private detail")
        ):
            from ATProject.urls import readiness

            response = readiness(None)
            self.assertEqual(response.status_code, 503)
            self.assertNotIn(b"private detail", response.content)

    def test_figure(self):
        from bs4 import BeautifulSoup

        from engine.markdown.postprocessors.asset_image_enhancer import (
            enhance_image_assets,
        )
        from engine.models import Asset, PostAsset

        asset = Asset.objects.create(
            title="Sample",
            key="survey",
            asset_type="image",
            status="ready",
            width=300,
            height=200,
        )
        attachment = PostAsset(
            post=self.post,
            asset=asset,
            comparison={"unit": "Parcels", "rows": [["1910", -1, ""]]},
        )
        with self.assertRaises(ValidationError):
            attachment.clean()
        attachment.comparison = {
            "unit": "Parcels",
            "rows": [["1900", 0, "A, row 1"], ["1910", 127, "B, row 2"]],
        }
        attachment.invert_in_dark = True
        attachment.long_description = "The survey added 127 parcels."
        attachment.figure_credit = "Editor <script>unsafe</script>"
        attachment.clean()
        attachment.save()
        html = enhance_image_assets(
            '<p><img src="/survey.png#asset-data:survey:image" alt="Survey"/></p>',
            {"post": self.post},
        )
        soup = BeautifulSoup(html, "html.parser")
        self.assertFalse(soup.find("script"))
        self.assertIn("dark-mode-invert", soup.img["class"])
        self.assertIn("B, row 2", soup.get_text())
        self.assertEqual([node["value"] for node in soup.select("meter")], ["0", "127"])

    def test_history_and_visibility(self):
        history = self.post.get_absolute_url() + "history/"
        with self.captureOnCommitCallbacks(execute=True):
            self.post.correction = "Counted the same observation twice."
            self.post.save()
        response = self.client.get(history)
        self.assertContains(response, "Counted the same")
        self.assertNotContains(response, "privateannotations")
        for update in (
            {"visibility": "unlisted"},
            {"visibility": "private"},
            {"visibility": "public", "is_deleted": True},
            {"is_deleted": False, "status": "draft"},
        ):
            Post.objects.filter(pk=self.post.pk).update(**update)
            self.assertEqual(self.client.get(history).status_code, 404)
            self.assertFalse(search_sources("River Maps"))
            self.assertNotContains(self.client.get("/library/"), "River Maps")

    def test_article_read_budget(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        self.client.get(self.post.get_absolute_url())
        with CaptureQueriesContext(connection) as queries:
            self.assertEqual(
                self.client.get(self.post.get_absolute_url()).status_code, 200
            )
        self.assertLessEqual(len(queries), 8)
        self.assertFalse(any(q["sql"].startswith("UPDATE") for q in queries))

    def test_archive_inventory_and_verified_copy(self):
        import hashlib
        from io import StringIO

        from django.core.files.base import ContentFile
        from django.core.files.storage import default_storage
        from django.core.management import call_command

        data = b"<p>Old study</p>"
        old = default_storage.save("sources/old.html", ContentFile(data))
        item = SourceFile.objects.create(
            source=self.source, file=old, sha256=hashlib.sha256(data).hexdigest()
        )
        call_command("move_research_files", stdout=StringIO())
        item.refresh_from_db()
        self.assertEqual(item.file.name, old)
        call_command("move_research_files", apply=True, stdout=StringIO())
        item.refresh_from_db()
        self.assertTrue(item.file.name.startswith("research/"))
        self.assertTrue(default_storage.exists(old))
        self.assertFalse(item.is_public)

    def test_archive_copy_verifies_unhashed_legacy_file(self):
        import hashlib
        from io import StringIO

        from django.core.files.base import ContentFile
        from django.core.files.storage import default_storage
        from django.core.management import call_command
        from django.core.management.base import CommandError

        original = b"<p>Preserve this source</p>"
        old = default_storage.save("sources/unhashed.html", ContentFile(original))
        item = SourceFile.objects.create(source=self.source, file=old)
        records = SourceFile.objects.filter(pk=item.pk)
        records.update(size=0, sha256="0" * 64)
        with self.assertRaises(CommandError):
            call_command(
                "move_research_files", id=item.pk, apply=True, stdout=StringIO()
            )
        self.assertEqual(records.get().file.name, old)
        records.update(sha256="")
        call_command("move_research_files", id=item.pk, stdout=StringIO())
        self.assertEqual(records.get().sha256, "")
        call_command("move_research_files", id=item.pk, apply=True, stdout=StringIO())
        item.refresh_from_db()
        self.assertEqual(item.sha256, hashlib.sha256(original).hexdigest())
        self.assertEqual(item.size, len(original))
        self.assertTrue(item.file.name.startswith("research/"))
        self.assertTrue(default_storage.exists(old))

    @patch(
        "engine.bibliography.link_checker.check_url", return_value={"status": "broken"}
    )
    @patch("engine.bibliography.link_checker.check_wayback_machine")
    def test_broken_links_need_consent(self, lookup, check):
        from engine.bibliography.link_checker import check_source_urls

        self.source.url = "https://example.com/record"
        self.source.save()
        check_source_urls()
        lookup.assert_not_called()

    def test_article_fixture(self):
        """Render the genuine article shell for the optional Playwright step."""
        import os
        from pathlib import Path

        author = get_user_model().objects.create(
            username="ada", first_name="Ada", last_name="Smith"
        )
        survey = Source.objects.create(
            title="City Survey Records",
            citation_key="survey",
            source_type="book",
            authors=[{"family": "Smith", "given": "M."}],
            issued_date={"date-parts": [[2024]]},
        )
        SourceFile.objects.create(
            source=survey,
            file=SimpleUploadedFile("survey.pdf", b"%PDF-1.7\nfixture"),
            is_public=True,
        )
        article = Post.objects.create(
            title="Where the old waterfront went",
            subtitle="A map in two parts",
            certainty=8,
            importance=10,
            rating="7.25",
            author=author,
            status="published",
            completion_status="finished",
            show_toc=True,
            abstract="Two maps place the river on different streets.",
            content_markdown="A city map can hide as much as it reveals. See [@survey, p. 14].\n\n## Comparing the surveys\n\n### Map scales\n\n#### Field measurements\n\n### Boundaries\n\n## Limits of the evidence\n\n"
            + "We compared the street grid with the survey records. " * 24,
        )
        update_post_derived_content.run(article.pk)
        response = self.client.get(article.get_absolute_url())
        self.assertContains(response, "City Survey Records")
        self.assertContains(response, "article-contents")
        from bs4 import BeautifulSoup

        soup = BeautifulSoup(response.content, "html.parser")
        nav = soup.select_one(".article-contents")
        ratings = soup.select(".article-ratings svg")
        self.assertEqual([svg.text.strip() for svg in ratings], ["8", "10"])
        self.assertIn("8 out of 10", ratings[0]["aria-label"])
        certainty, importance = [
            tip.get_text(" ", strip=True)
            for tip in soup.select(".article-ratings .tooltip-content")
        ]
        self.assertIn("8 out of 10", certainty)
        self.assertIn("facts are accurate", certainty)
        self.assertIn("conclusions are sound", certainty)
        self.assertIn("10 out of 10", importance)
        self.assertIn("wider public", importance)
        self.assertNotIn("7.25", soup.select_one("#page-metadata").get_text())
        history = soup.select_one(".page-date-range .publication-history")
        self.assertEqual(history["href"], article.get_absolute_url() + "history/")
        self.assertIn("Publication history", history["aria-label"])
        self.assertFalse(history.get_text(strip=True))
        dates, clock = soup.select(".page-date-range .tooltip-trigger")
        self.assertTrue(dates.find("time"))
        self.assertIsNone(dates.find("a"))
        self.assertEqual(clock.find("a"), history)
        self.assertNotEqual(dates["data-tooltip-target"], clock["data-tooltip-target"])
        self.assertNotIn(
            "history", soup.find(id=dates["data-tooltip-target"]).get_text().lower()
        )
        self.assertEqual(
            soup.find(id=clock["data-tooltip-target"]).get_text(strip=True),
            "View publication history",
        )
        self.assertTrue(history.select_one('svg[aria-hidden="true"]'))
        self.assertEqual(len(soup.select(".publication-history")), 1)
        self.assertEqual(
            [tag.get_text(strip=True) for tag in nav.select(".section-index")],
            ["1", "1.1", "1.1.1", "1.2", "2"],
        )
        self.assertTrue(nav.select_one("details[open] > summary.contents-label"))
        self.assertTrue(nav.select_one('.contents-supplements a[href="#references"]'))
        self.assertFalse(nav.select(".contents-supplements .section-index"))
        if output := os.environ.get("ARTICLE_BROWSER_FIXTURE"):
            Path(output).write_bytes(response.content)

    def test_flat_legacy_headings_with_empty_children(self):
        from engine.markdown.extensions.toc_extractor import normalize_toc_structure

        tree = normalize_toc_structure(
            [
                {"id": "a", "title": "First", "level": 2, "children": []},
                {"id": "b", "title": "Inset", "level": 4, "children": []},
                {"id": "c", "title": "Next", "level": 2, "children": []},
            ]
        )
        self.assertEqual([node["id"] for node in tree], ["a", "c"])
        self.assertEqual(tree[0]["children"][0]["id"], "b")
