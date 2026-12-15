"""Follow-up regressions through actual editor, review and monitoring routes."""

from datetime import timedelta
from unittest.mock import Mock, patch

from bs4 import BeautifulSoup
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from engine.bibliography.tasks import resume_reviewed_pdf
from engine.bibliography.zotero_sync import sync_zotero_library
from engine.models import (
    Asset,
    AssetCollection,
    Page,
    Post,
    PostAsset,
    PostCitation,
    PostWorkingCopy,
    SiteSettings,
    Source,
    SourceFile,
    Tag,
)
from engine.render_queue import request_render

from . import test_admin_desk


class RecoveryTests(TestCase):
    fields = test_admin_desk.DeskTests.fields

    def setUp(self):
        self.editor = get_user_model().objects.create_superuser("author")
        self.client.force_login(self.editor)
        self.post = Post.objects.create(
            author=self.editor,
            title="Live",
            content_markdown="Saved",
            status="published",
        )
        self.url = reverse("admin:engine_post_change", args=[self.post.pk])

    def preview(self, comparison, *keys):
        self.assertEqual(comparison.status_code, 200)
        soup = BeautifulSoup(comparison.content, "html.parser")
        values = {
            i["name"]: i["value"]
            for i in soup.select(
                "input[type=hidden][name^=_compare],button[name=_preview_selection]"
            )
        }
        self.assertIn("_preview_selection", values)
        return self.client.post(self.url, {**values, "_take": list(keys)})

    def test_stale_submission_and_guard(self):
        data = self.fields()
        self.client.post(self.url, {**data, "title": "Another editor"})
        compare = self.client.post(
            self.url, {**data, "content_markdown": "Older tab", "_apply_post": "1"}
        )
        self.assertContains(compare, "Nothing was overwritten")
        self.assertContains(compare, "Another editor")
        preview = self.preview(compare, "content_markdown")
        self.assertContains(preview, "Older tab")
        self.assertEqual(
            preview.context["adminform"].form["title"].value(), "Another editor"
        )
        self.assertEqual(self.fields()["content_markdown"], "Saved")
        self.client.post(self.url, {**self.fields(), "title": "Third"})
        self.assertContains(self.preview(compare, "content_markdown"), "Compare again")
        self.assertEqual(self.fields()["title"], "Third")

    def test_full_rebase(self):
        tag = Tag.objects.create(name="Atlas", slug="atlas")
        asset = Asset.objects.create(key="chart", title="Chart", asset_type="image")
        attachment = PostAsset.objects.create(
            post=self.post, asset=asset, custom_caption="Original"
        )
        data = self.fields()
        data.update(title="Shared", tags=[str(tag.pk)], content_markdown="Earlier")
        data["post_assets-0-custom_caption"] = "Alternative"
        self.client.post(self.url, data)
        self.post.title = "Latest"
        self.post.save()
        comparison = self.client.get(self.url, {"compare": "shared"})
        self.assertContains(comparison, "Alternative")
        self.assertContains(comparison, "Atlas")
        preview = self.preview(comparison, "tags", "post_assets:0", "content_markdown")
        self.assertEqual(preview.context["adminform"].form["title"].value(), "Latest")
        self.assertContains(preview, "Alternative")
        self.assertNotContains(preview, 'name="_apply_post"')
        self.assertEqual(PostWorkingCopy.objects.get().fields["title"], ["Shared"])
        token = BeautifulSoup(preview.content, "html.parser").select_one(
            "input[name=_rebase]"
        )["value"]
        with patch.object(self.client, "get", return_value=preview):
            staged = self.fields()
        self.assertEqual(staged["_rebase"], token)
        self.assertEqual(staged["tags"], [str(tag.pk)])
        self.assertEqual(staged["post_assets-0-custom_caption"], "Alternative")
        self.assertEqual(self.client.post(self.url, staged).status_code, 302)
        self.assertEqual(self.fields()["post_assets-0-custom_caption"], "Alternative")
        saved = self.client.post(self.url, {**self.fields(), "_apply_post": "1"})
        self.assertEqual(
            saved.status_code,
            302,
            BeautifulSoup(saved.content, "html.parser").select(".errorlist"),
        )
        attachment.refresh_from_db()
        self.assertEqual(attachment.custom_caption, "Alternative")
        self.assertEqual(self.post.tags.get(), tag)

    def test_recover_new_related_entries(self):
        source = Source.objects.create(citation_key="map", title="Map")
        asset = Asset.objects.create(key="photo", title="Overlook", asset_type="image")
        fields = self.fields()
        fields.update(
            {
                "further_reading-TOTAL_FORMS": "1",
                "further_reading-0-source": str(source.pk),
                "further_reading-0-note": "See map",
                "further_reading-0-position": "1",
                "post_assets-0-asset": str(asset.pk),
                "post_assets-0-order": "1",
                "post_assets-0-custom_alt_text": "Overlook",
            }
        )
        self.client.post(self.url, fields)
        response = self.client.get(self.url, {"compare": "shared"})
        preview = self.preview(response, "further_reading:0", "post_assets:0")
        with patch.object(self.client, "get", return_value=preview):
            staged = self.fields()
        self.assertEqual(staged["post_assets-0-asset"], [str(asset.pk)])
        self.assertEqual(staged["further_reading-0-note"], "See map")
        result = self.client.post(self.url, {**staged, "_apply_post": "1"})
        self.assertEqual(
            result.status_code,
            302,
            BeautifulSoup(result.content, "html.parser").select(".errorlist"),
        )
        self.assertEqual(self.post.further_reading.get().source, source)
        self.assertEqual(self.post.post_assets.get().asset, asset)

    def test_page_private_and_discard(self):
        page = Page.objects.create(
            slug="about", title="About", content="Intro", is_active=True
        )
        self.url = reverse("admin:engine_page_change", args=[page.pk])
        data = {**self.fields(), "title": "Draft", "content": "Old body"}
        recovery = reverse("admin:engine_page_recovery")
        self.client.post(recovery, {**data, "_recovery_object": page.pk})
        self.client.post(self.url, data)
        self.client.post(self.url, {**self.fields(), "_discard_copy": "1"})
        page.title = "Current"
        page.save()
        for kind in ["discarded", "private"]:
            preview = self.preview(
                self.client.get(self.url, {"compare": kind}), "content"
            )
            form = preview.context["adminform"].form
            self.assertEqual(form["title"].value(), "Current")
            self.assertEqual(form["content"].value(), "Old body")
        self.client.force_login(get_user_model().objects.create_superuser("other"))
        self.assertEqual(
            self.client.get(self.url, {"compare": "private"}).status_code, 302
        )
        self.assertEqual(self.fields()["content"], "Intro")

    def test_copy_filter_is_separate_from_author(self):
        editor = get_user_model().objects.create_superuser("other")
        self.client.force_login(editor)
        self.client.post(self.url, self.fields())
        url = reverse("admin:engine_post_changelist")
        self.assertEqual(
            self.client.get(url, {"copy_editor": "mine"}).context["cl"].result_count, 1
        )
        self.client.force_login(self.editor)
        self.assertEqual(
            self.client.get(url, {"copy_editor": "mine"}).context["cl"].result_count, 0
        )
        self.assertEqual(
            self.client.get(url, {"copy_editor": editor.pk}).context["cl"].result_count,
            1,
        )

    def test_delays(self):
        old = timezone.now() - timedelta(minutes=22)
        Post.objects.filter(pk=self.post.pk).update(
            render_pending=True, render_pending_since=old
        )
        request_render(self.post.pk, enqueue=False)
        self.post.refresh_from_db()
        self.assertEqual(self.post.render_pending_since, old)
        cfg = SiteSettings.load()
        cfg.enable_scheduled_publishing = True
        cfg.save()
        Post.objects.create(
            title="Due",
            author=self.editor,
            status="scheduled",
            published_at=old,
            content_markdown="Pending",
        )
        response = self.client.get(reverse("admin:index"))
        self.assertContains(response, "Check now · Pending render")
        self.assertContains(response, "Check now · Overdue publication")
        self.assertContains(response, self.url)
        self.assertEqual(
            self.client.get(
                reverse("admin:engine_post_changelist"), {"editorial": "delayed"}
            )
            .context["cl"]
            .result_count,
            1,
        )
        cfg.enable_scheduled_publishing = False
        cfg.save()
        self.assertNotContains(
            self.client.get(reverse("admin:index")), "Check now · Overdue publication"
        )


class ResearchTests(TestCase):
    def setUp(self):
        cache.delete("site_settings")
        self.addCleanup(cache.delete, "site_settings")
        cfg = SiteSettings.load()
        cfg.zotero_library_id = "1"
        cfg.save()
        self.user = get_user_model().objects.create_superuser("editor")
        self.client.force_login(self.user)
        self.source = Source.objects.create(
            title="Local",
            citation_key="local",
            zotero_key="ONE",
            zotero_raw={"title": "Original"},
        )
        self.url = reverse("admin:desk_sync")
        self.zot = Mock(links={})
        self.zot.last_modified_version.return_value = 20
        self.zot.top.return_value = {"items": [{"id": "ONE", "title": "Incoming"}]}
        self.zot.children.return_value = [
            {
                "key": "child",
                "data": {"itemType": "attachment", "contentType": "application/pdf"},
            }
        ]
        self.zot.file.return_value = b"%PDF-1.4 example"
        client = patch(
            "engine.bibliography.zotero_sync.get_zotero_client", return_value=self.zot
        )
        client.start()
        self.addCleanup(client.stop)

    def resolve(self, download=True):
        stats = sync_zotero_library(download_attachments=download)
        self.assertEqual(stats["conflicts"], 1)
        token = self.client.get(self.url).context["rows"][0].token
        with (
            patch.object(resume_reviewed_pdf, "delay") as queued,
            self.captureOnCommitCallbacks(execute=True),
        ):
            self.client.post(self.url, {"source": self.source.pk, "token": token})
        self.source.refresh_from_db()
        return queued

    def test_resume_only_pdf(self):
        task = self.resolve()
        task.assert_called_once()
        self.assertEqual(self.source.zotero_pdf_issue, "pending")
        for _ in range(2):
            resume_reviewed_pdf.run(*task.call_args.args)
        self.zot.top.return_value = {"items": []}
        sync_zotero_library()
        self.zot.file.assert_called_once()
        self.assertFalse(self.source.files.get().is_public)
        self.source.refresh_from_db()
        self.assertEqual(self.source.title, "Local")
        self.assertEqual(self.source.zotero_pdf_issue, "")

    def test_failed_transfer_remains_retryable(self):
        self.zot.file.side_effect = TimeoutError
        resume_reviewed_pdf.run(*self.resolve().call_args.args)
        self.source.refresh_from_db()
        self.assertEqual(self.source.zotero_pdf_issue, "transfer")
        self.assertEqual(
            self.client.get(
                reverse("admin:engine_source_changelist"), {"review": "pdf"}
            )
            .context["cl"]
            .result_count,
            1,
        )

    def test_metadata_only(self):
        self.resolve(False).assert_not_called()
        self.zot.children.assert_not_called()

    def test_no_attachment(self):
        self.zot.children.return_value = []
        resume_reviewed_pdf.run(*self.resolve().call_args.args)
        self.source.refresh_from_db()
        self.assertEqual(self.source.zotero_pdf_issue, "unavailable")
        url = reverse("admin:engine_source_changelist")
        self.assertEqual(
            self.client.get(url, {"review": "pdf"}).context["cl"].result_count, 0
        )
        self.assertEqual(
            self.client.get(url, {"review": "unavailable"}).context["cl"].result_count,
            1,
        )

    def test_library_changed_before_delivery(self):
        args = self.resolve().call_args.args
        SiteSettings.objects.filter(pk=1).update(zotero_library_id="5")
        resume_reviewed_pdf.run(*args)
        self.zot.children.assert_not_called()

    def test_existing_file_and_review(self):
        file = SourceFile.objects.create(
            source=self.source,
            file=SimpleUploadedFile("private.pdf", b"%PDF-1.4 test"),
            is_public=True,
        )
        self.resolve().assert_not_called()
        url = reverse("admin:desk_archive")
        token = self.client.get(url).context["rows"][0].token
        self.client.post(
            url,
            {
                "decision": "review",
                "note": "License confirmation on file",
                "file": file.pk,
                "token": token,
            },
        )
        file.refresh_from_db()
        self.assertEqual(file.rights_checked_by, self.user)
        self.assertTrue(file.is_public)
        self.client.post(url, {"decision": "revoke", "file": file.pk, "token": token})
        file.refresh_from_db()
        self.assertTrue(file.is_public)
        listing = reverse("admin:engine_source_changelist")
        self.assertContains(self.client.get(listing), "Approved · awaiting citation")
        post = Post.objects.create(
            author=self.user,
            status="published",
            published_at=timezone.now(),
            title="Live",
            content_markdown="Cited",
        )
        PostCitation.objects.create(post=post, source=self.source, position=1)
        self.assertContains(self.client.get(listing), "Reader access")
        file.file = SimpleUploadedFile("other.pdf", b"%PDF-1.4 other")
        file.save()
        self.assertFalse(file.is_public)
        self.assertIsNone(file.rights_checked_at)
        viewer = get_user_model().objects.create_user("viewer", is_staff=True)
        viewer.user_permissions.add(Permission.objects.get(codename="view_source"))
        self.client.force_login(viewer)
        self.assertNotContains(self.client.get(listing), "Review rights")
        self.assertEqual(self.client.get(url).status_code, 403)

    def test_collection_retains_flag(self):
        c = AssetCollection.objects.create(
            name="Charts", is_public=True, user=self.user
        )
        response = self.client.get(
            reverse("admin:engine_assetcollection_change", args=[c.pk])
        )
        self.assertContains(response, "do not restrict direct file URLs")
        self.assertNotContains(response, 'name="is_public"')
        self.assertNotContains(
            self.client.get(reverse("admin:engine_assetcollection_changelist")), "🌍"
        )
