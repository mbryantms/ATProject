"""Behavior checks for archive review, media publication and Zotero sync."""

from unittest.mock import Mock, patch

from django.contrib.admin.models import LogEntry
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from engine.archive_form import ArchiveReviewForm
from engine.bibliography.tasks import resync_zotero_sources
from engine.bibliography.zotero_sync import sync_zotero_library
from engine.markdown.lint import lint_markdown
from engine.markdown.preprocessors.asset_resolver import resolve_asset_keys
from engine.models import (
    Asset,
    AssetTag,
    Page,
    Post,
    PostAsset,
    PostCitation,
    SiteSettings,
    Source,
    SourceFile,
    SyncRun,
)


def pdf(content):
    return SimpleUploadedFile("file.pdf", b"%PDF-1.7 " + content)


class ArchiveTests(TestCase):
    def setUp(self):
        self.source = Source.objects.create(citation_key="paper", title="Review")
        self.file = SourceFile.objects.create(
            source=self.source, file=pdf(b"first"), is_public=True
        )

    def test_different_bytes_require_a_second_review(self):
        author = get_user_model().objects.create_superuser("reviewer", password="x")
        post = Post.objects.create(
            title="Report",
            status="published",
            published_at=timezone.now(),
            author=author,
            visibility="public",
            content_markdown="[@paper]",
        )
        PostCitation.objects.create(source=self.source, post=post, position=1)
        url = self.file.get_absolute_url()
        self.assertEqual(self.client.get(url).status_code, 200)
        self.client.force_login(author)
        response = self.client.get(
            reverse("admin:engine_source_change", args=[self.source.pk])
        )
        self.assertContains(response, "files-0-review_version")
        self.client.logout()
        old = ArchiveReviewForm(instance=self.file)["review_version"].value()
        form = ArchiveReviewForm(
            {"review_version": old, "is_public": "on"},
            {"file": pdf(b"replacement")},
            instance=self.file,
        )
        self.assertTrue(form.is_valid(), form.errors)
        form.save()
        self.file.refresh_from_db()
        self.assertFalse(self.file.is_public)
        self.assertEqual(self.client.get(url).status_code, 404)
        stale = ArchiveReviewForm(
            {"review_version": old, "is_public": "on"}, instance=self.file
        )
        self.assertFalse(stale.is_valid())
        fresh = ArchiveReviewForm(instance=self.file)["review_version"].value()
        reviewed = ArchiveReviewForm(
            {"review_version": fresh, "is_public": "on"}, instance=self.file
        )
        self.assertTrue(reviewed.is_valid(), reviewed.errors)
        reviewed.save()
        self.assertEqual(self.client.get(url).status_code, 200)
        post.citations.all().delete()
        self.assertEqual(self.client.get(url).status_code, 404)

    def test_stale_inline_cannot_share_replacement_or_undo_revocation(self):
        self.client.force_login(
            get_user_model().objects.create_superuser("staff", password="x")
        )
        url = reverse("admin:engine_source_change", args=[self.source.pk])

        def token():
            inline = self.client.get(url).context["inline_admin_formsets"][0]
            return inline.formset.forms[0]["review_version"].value()

        data = {
            "url_status": "unchecked",
            "title": self.source.title,
            "source_type": "article-journal",
            "files-TOTAL_FORMS": 1,
            "files-INITIAL_FORMS": 1,
            "files-0-id": self.file.pk,
            "files-0-is_public": "on",
            "files-0-review_version": token(),
            "_save": 1,
        }
        response = self.client.post(url, {**data, "files-0-file": pdf(b"changed")})
        self.assertEqual(
            response.status_code,
            302,
            response.context["errors"] if response.status_code == 200 else None,
        )
        self.file.refresh_from_db()
        self.assertFalse(self.file.is_public)
        self.assertContains(self.client.post(url, data), "Reload and review")
        data["files-0-review_version"] = token()
        self.assertEqual(self.client.post(url, data).status_code, 302)
        self.file.refresh_from_db()
        self.assertTrue(self.file.is_public)
        self.assertTrue(
            LogEntry.objects.filter(
                change_message__contains=f"Reader sharing approved · file #{self.file.pk} · SHA-256 {self.file.sha256}"
            ).exists()
        )
        self.file.is_public = False
        self.file.save()
        self.assertContains(self.client.post(url, data), "Reload and review")
        self.file.refresh_from_db()
        self.assertFalse(self.file.is_public)

    def test_label_and_same_digest_preserve_approval(self):
        self.file.label = "Supplement"
        self.file.save(update_fields=["label"])
        self.file.file = pdf(b"first")
        self.file.save(update_fields=["file"])
        self.file.refresh_from_db()
        self.assertTrue(self.file.is_public)
        self.file.file = pdf(b"second")
        self.file.save(update_fields=["file"])
        self.file.refresh_from_db()
        self.assertFalse(self.file.is_public)


class MediaTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_superuser("editor", password="x")
        self.client.force_login(self.user)
        self.asset = Asset.objects.bulk_create(
            [
                Asset(
                    key="img-chart",
                    title="Chart",
                    asset_type="image",
                    file="assets/chart.png",
                )
            ]
        )[0]
        self.tag = AssetTag.objects.create(name="Reviewed")
        self.url = reverse("admin:engine_asset_changelist")
        self.article = Post.objects.create(
            title="Report",
            author=self.user,
            content_markdown="![Chart](@asset:img-chart)",
        )

    def test_legacy_embed_refresh_is_opt_in_and_clears_both_caches(self):
        Asset.objects.filter(pk=self.asset.pk).update(status=Asset.Status.ARCHIVED)
        Post.objects.filter(pk=self.article.pk).update(
            content_markdown="Text",
            abstract="![Chart](@asset:img-chart)",
            render_pending=False,
            content_html_cached="body",
            abstract_html="stale",
        )
        call_command("refresh_withheld_media")
        self.article.refresh_from_db()
        self.assertEqual(self.article.abstract_html, "stale")
        self.assertFalse(self.article.render_pending)
        call_command("refresh_withheld_media", "--apply")
        self.article.refresh_from_db()
        self.assertTrue(self.article.render_pending)
        self.assertEqual(self.article.abstract_html, "")
        self.assertEqual(self.article.content_html_cached, "")

    def bulk(self, filters, **changes):
        return self.client.post(
            self.url + "?" + filters,
            {
                "action": "bulk_edit_assets",
                "apply": "1",
                "_selected_action": self.asset.pk,
                "asset_tags": [self.tag.pk],
                "tag_mode": "add",
                **changes,
            },
        )

    def test_filter_membership_can_change_in_same_edit(self):
        Post.objects.filter(pk=self.article.pk).update(
            render_pending=False, content_html_cached="stale"
        )
        for filters, changes, mode in [
            ("quality=alt", dict(alt_text="Data"), "add"),
            ("quality=rights", dict(credit="Editor", license="CC0"), "remove"),
            ("status__exact=ready", dict(status="archived"), "replace"),
        ]:
            response = self.bulk(filters, tag_mode=mode, **changes)
            self.assertEqual(response.status_code, 302)
            self.asset.refresh_from_db()
            self.assertEqual(
                self.asset.asset_tags.filter(pk=self.tag.pk).exists(), mode != "remove"
            )
            for field, value in changes.items():
                self.assertEqual(getattr(self.asset, field), value)
        self.article.refresh_from_db()
        self.assertTrue(self.article.render_pending)
        self.assertEqual(self.article.content_html_cached, "")

    def test_noop_and_rollback(self):
        response = self.bulk("", tag_mode="skip")
        from django.contrib.messages import get_messages

        self.assertIn(
            "Metadata changed on 0", str(list(get_messages(response.wsgi_request))[-1])
        )
        with (
            patch(
                "engine.admin.asset.refresh_assets",
                side_effect=RuntimeError("rollback"),
            ),
            self.assertRaises(RuntimeError),
        ):
            self.bulk("quality=alt", alt_text="New")
        self.asset.refresh_from_db()
        self.assertFalse(self.asset.alt_text)
        self.assertFalse(self.asset.asset_tags.exists())

    def test_processing_item_cannot_be_promoted_by_bulk_action(self):
        Asset.objects.filter(pk=self.asset.pk).update(
            status="processing", alt_text="Chart"
        )
        self.bulk("", status="ready")
        self.asset.refresh_from_db()
        self.assertEqual(self.asset.status, "processing")

    def test_identity_is_locked_and_report_covers_direct_use(self):
        url = reverse("admin:engine_asset_change", args=[self.asset.pk])
        response = self.client.get(url)
        form = response.context["adminform"].form
        self.assertNotIn("file", form.fields)
        self.assertNotIn("key", form.fields)
        self.assertContains(response, "0 attachments")
        report = reverse("admin:engine_asset_usage", args=[self.asset.pk])
        self.assertContains(response, report)
        self.assertContains(self.client.get(report), "Report")

    def test_alias_and_global_key_obey_same_rules_after_cache_warmup(self):
        PostAsset.objects.create(post=self.article, asset=self.asset, alias="plot")
        text = "![Chart](@plot) ![Chart](@asset:img-chart)"
        self.assertEqual(
            resolve_asset_keys(text, {"post": self.article}).count("assets/chart.png"),
            2,
        )
        for state in (
            {"status": "archived"},
            {"is_public": False},
            {"permissions": {"group": 1}},
            {"is_deleted": True},
        ):
            fields = {
                "status": "ready",
                "is_public": True,
                "permissions": {},
                "is_deleted": False,
                **state,
            }
            Asset.all_objects.filter(pk=self.asset.pk).update(**fields)
            self.assertNotIn(
                "assets/chart.png", resolve_asset_keys(text, {"post": self.article})
            )
            findings = lint_markdown(
                text, post_assets=self.article.post_assets.select_related("asset")
            )
            self.assertEqual(sum(item.kind == "asset" for item in findings), 2)

    def test_page_refresh_removes_unavailable_asset(self):
        page = Page.objects.create(
            title="Page", slug="chart", content="![Chart](@asset:img-chart)"
        )
        self.assertIn("assets/chart.png", page.content_html)
        self.bulk("", is_public="0")
        page.refresh_from_db()
        self.assertNotIn("assets/chart.png", page.content_html)

    def test_rename_or_replacement_requires_new_record(self):
        self.asset.key = "img-renamed"
        with self.assertRaises(ValidationError):
            self.asset.save()
        self.asset.refresh_from_db()
        self.asset.file = pdf(b"other")
        with self.assertRaises(ValidationError):
            self.asset.save(update_fields=["file"])

    def test_generation_dispatches_once_after_commit(self):
        with (
            self.settings(TESTING=False),
            patch("engine.utils.refresh_asset_metadata", return_value={"updated": []}),
            patch("engine.tasks.extract_metadata_async.delay") as metadata,
            patch("engine.tasks.generate_renditions_async.delay") as renditions,
            self.captureOnCommitCallbacks(execute=True),
        ):
            record = Asset.objects.create(
                title="Uploaded",
                asset_type="image",
                file=SimpleUploadedFile("figure.png", b"synthetic fixture"),
            )
            metadata.assert_not_called()
            renditions.assert_not_called()
        metadata.assert_called_once_with(record.pk)
        renditions.assert_called_once_with(record.pk)

    def test_drawer_saves_text_and_focal_point_atomically(self):
        url = reverse("admin:engine_post_update_asset")
        data = dict(
            key=self.asset.key,
            title="Revised",
            caption="Figure 1",
            focal_point_x="0.4",
            focal_point_y="0.6",
        )
        for change in ({"alt_text": ""}, {"title": "x" * 256}, {"alt_text": "x" * 256}):
            self.assertEqual(self.client.post(url, {**data, **change}).status_code, 400)
            self.asset.refresh_from_db()
            self.assertEqual(self.asset.title, "Chart")
            self.assertIsNone(self.asset.focal_point_x)
        self.assertEqual(
            self.client.post(url, {**data, "alt_text": "Updated chart"}).status_code,
            200,
        )
        self.asset.refresh_from_db()
        self.assertEqual(self.asset.title, "Revised")
        self.assertEqual(self.asset.caption, "Figure 1")
        self.assertAlmostEqual(float(self.asset.focal_point_x), 0.4)

    def test_staged_alias_uses_unsaved_attachment(self):
        draft = Post(title="Draft")
        draft._editor_assets = [
            PostAsset(alias="review", asset=self.asset, custom_alt_text="Edited")
        ]
        self.assertIn(
            "![Edited](", resolve_asset_keys("![](@review)", {"content_object": draft})
        )


class LibraryTests(TestCase):
    def setUp(self):
        cache.delete("site_settings")
        self.addCleanup(cache.delete, "site_settings")
        self.settings = SiteSettings.load()
        self.settings.zotero_library_id = "1"
        self.settings.save()

    @patch("engine.bibliography.zotero_sync.get_zotero_client")
    def test_reviewed_switch_separates_identical_remote_keys(self, client):
        self.settings.zotero_last_sync_version = 99
        self.settings.zotero_api_key = "sample-old-key"
        self.settings.save()
        old = Source.objects.create(citation_key="old", title="First", zotero_key="ABC")
        url = reverse("admin:engine_switch_library")
        self.client.force_login(
            get_user_model().objects.create_user("reader", is_staff=True)
        )
        self.assertEqual(self.client.get(url).status_code, 403)
        self.client.force_login(get_user_model().objects.create_superuser("switcher"))
        self.assertContains(
            self.client.get(reverse("admin:engine_sitesettings_change", args=[1])), url
        )
        data = {"kind": "group", "number": "1"}
        preview = self.client.post(url, data)
        self.assertNotContains(preview, "sample-old-key")
        self.assertEqual(preview.context["leaving"], 1)
        token = preview.context["token"]
        self.assertContains(
            self.client.post(url, {**data, "number": "2", "confirm": token}), "expired"
        )
        run = SyncRun.objects.create(scope="test")
        self.assertContains(
            self.client.post(url, {**data, "confirm": token}), "still open"
        )
        run.finished = timezone.now()
        run.save()
        self.assertEqual(
            self.client.post(url, {**data, "confirm": token}).status_code, 302
        )
        self.settings.refresh_from_db()
        self.assertEqual(self.settings.library_scope, "group:1")
        self.assertEqual(self.settings.zotero_last_sync_version, 0)
        self.assertFalse(self.settings.zotero_api_key)
        self.assertEqual(sync_zotero_library(expected_library="user:1")["errors"], 1)
        client.assert_not_called()
        zot = Mock(links={})
        client.return_value = zot
        zot.last_modified_version.return_value = 3
        zot.top.return_value = {
            "items": [
                {"id": "ABC", "title": "Different article", "type": "article-journal"}
            ]
        }
        stats = sync_zotero_library(download_attachments=False)
        self.assertEqual(stats["created"], 1)
        self.assertNotIn("since", zot.top.call_args.kwargs)
        old.refresh_from_db()
        self.assertEqual(old.title, "First")
        self.assertEqual(old.zotero_library, "user:1")
        self.assertEqual(
            Source.objects.get(zotero_library="group:1").title, "Different article"
        )
        self.assertEqual(resync_zotero_sources.run([old.pk])["inactive_library"], 1)
        zot.item.assert_not_called()
        back = self.client.post(url, {"kind": "user", "number": "1"})
        self.assertEqual(back.context["matches"], 1)
        self.assertEqual(back.context["returning"], 1)

    @patch("engine.bibliography.zotero_sync.get_zotero_client")
    def test_prefixed_csl_id_is_retained_but_api_uses_only_item_key(self, client):
        item = {"id": "12345678/AB4CDE89", "type": "article-journal", "title": "Maps"}
        zot = Mock(links={})
        client.return_value = zot
        zot.last_modified_version.return_value = 1
        zot.top.return_value = {"items": [item]}
        zot.children.return_value = []
        self.assertEqual(sync_zotero_library()["created"], 1)
        zot.children.assert_called_once_with("AB4CDE89")
        source = Source.objects.get(zotero_key=item["id"])
        zot.item.return_value = {"items": [dict(item, title="Revised maps")]}
        self.assertEqual(resync_zotero_sources.run([source.pk])["updated"], 1)
        zot.item.assert_called_once_with("AB4CDE89", format="csljson")
        zot.children.assert_called_with("AB4CDE89")
        source.refresh_from_db()
        self.assertEqual(source.zotero_key, item["id"])
        self.assertEqual(source.title, "Revised maps")
        zot.item.return_value = {"items": [dict(item, id="99999999/AB4CDE89")]}
        self.assertEqual(resync_zotero_sources.run([source.pk])["errors"], 1)
        source.refresh_from_db()
        self.assertEqual(source.title, "Revised maps")

    def test_switch_refused_but_credential_rotation_allowed(self):
        self.settings.zotero_last_sync_version = 90
        self.settings.save()
        self.settings.zotero_api_key = "new-example"
        self.settings.save()
        self.settings.zotero_library_type = "group"
        with self.assertRaises(ValidationError):
            self.settings.save()
        self.settings.refresh_from_db()
        self.assertEqual(self.settings.zotero_api_key, "new-example")
        self.assertEqual(self.settings.zotero_last_sync_version, 90)

    def test_linked_items_block_library_switch_even_before_first_complete_sync(self):
        Source.objects.create(title="Example", citation_key="sample", zotero_key="ONE")
        self.settings.zotero_library_id = "2"
        with self.assertRaises(ValidationError):
            self.settings.full_clean()

    @patch("engine.bibliography.zotero_sync.get_zotero_client")
    def test_attachment_failure_blocks_watermark_and_selected_retry_succeeds(
        self, client
    ):
        item = {"id": "ONE", "title": "Analysis", "type": "article-journal"}
        zot = Mock(links={})
        client.return_value = zot
        zot.last_modified_version.return_value = 20
        zot.top.return_value = {"items": [item]}
        zot.item.return_value = item
        zot.children.side_effect = TimeoutError
        stats = sync_zotero_library()
        self.assertEqual(stats["attachments_lookup_failed"], 1)
        self.settings.refresh_from_db()
        self.assertEqual(self.settings.zotero_last_sync_version, 0)
        source = Source.objects.get(zotero_key="ONE")
        zot.children.side_effect = None
        zot.children.return_value = [
            {
                "key": key,
                "data": {"itemType": "attachment", "contentType": "application/pdf"},
            }
            for key in ("A", "B")
        ]
        zot.file.side_effect = PermissionError
        fail = resync_zotero_sources.run([source.pk])
        self.assertFalse(fail["success"])
        self.assertEqual(fail["attachments_transfer_failed"], 1)
        zot.file.assert_called_once_with("A")
        reviewer = get_user_model().objects.create_superuser(username="librarian")
        self.client.force_login(reviewer)
        queue = reverse("admin:engine_source_changelist") + "?review=pdf"
        self.assertContains(self.client.get(queue), "PDF download failed")
        self.assertContains(self.client.get(reverse("admin:desk_sync")), queue)
        zot.file.side_effect = None
        zot.file.return_value = b"%PDF-1.4 paper"
        retry = resync_zotero_sources.run([source.pk])
        self.assertTrue(retry["success"])
        self.assertEqual(self.client.get(queue).context["cl"].result_count, 0)
        self.assertEqual(retry["attachments_downloaded"], 1)
        self.assertFalse(source.files.get().is_public)
        self.assertEqual(
            resync_zotero_sources.run([source.pk])["attachments_skipped"], 1
        )
        self.assertEqual(
            SyncRun.objects.filter(counts__attachments_failed=1).count(), 2
        )
