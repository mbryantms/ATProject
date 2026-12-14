"""Release checks using only test database records and test file storage."""

from datetime import timedelta
from io import BytesIO, StringIO
from unittest.mock import patch

from bs4 import BeautifulSoup
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.db import connection
from django.test import Client, TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from engine.admin.media_cleanup import candidates
from engine.bibliography.zotero_sync import import_existing
from engine.models import (
    Asset,
    AssetMetadata,
    AssetRendition,
    Page,
    Post,
    PostCitation,
    PostRevision,
    PostWorkingCopy,
    SiteSettings,
    Source,
    SourceFile,
    ZoteroProposal,
)
from engine.tasks import (
    cleanup_orphaned_assets,
    publish_scheduled_posts,
    update_post_derived_content,
)
from engine.tests import test_admin_desk


class ReleaseTests(TestCase):
    fields = test_admin_desk.DeskTests.fields

    @classmethod
    def setUpTestData(cls):
        cls.editor = get_user_model().objects.create_superuser(
            username="reviewer", password="unused"
        )
        cls.post = Post.objects.create(
            author=cls.editor, title="Review", slug="review", content_markdown="Draft"
        )
        cls.url = reverse("admin:engine_post_change", args=[cls.post.pk])

    def setUp(self):
        self.client.force_login(self.editor)

    def test_compact_media_reports(self):
        photo, doc = Asset.objects.bulk_create(
            [
                Asset(
                    key="img-river",
                    title="Survey",
                    asset_type="image",
                    file="assets/original.jpg",
                ),
                Asset(
                    key="doc-river",
                    title="Notes",
                    asset_type="document",
                    file="assets/source.pdf",
                ),
            ]
        )
        AssetMetadata.objects.bulk_create(
            [
                AssetMetadata(
                    asset=photo, camera_model="Camera <test>", average_color="#bababa"
                ),
                AssetMetadata(asset=doc, author="River Office"),
            ]
        )
        versions = AssetRendition.objects.bulk_create(
            [
                AssetRendition(
                    asset=photo,
                    width=w,
                    height=w,
                    format="webp",
                    file=f"assets/report-{w}.webp",
                    file_size=w * 50,
                    status="completed" if w != 100 else "failed",
                )
                for w in (100, 400, 800, 2400)
            ]
        )
        for name, record in (("assetmetadata", photo), ("assetrendition", versions[0])):
            response = self.client.get(reverse(f"admin:engine_{name}_changelist"))
            self.assertEqual(response.status_code, 200)
            soup = BeautifulSoup(response.content, "html.parser")
            thumb = soup.select("#result_list img.mk-report-thumb")
            self.assertEqual(
                len(thumb), 1 if name == "assetmetadata" else len(versions)
            )
            for img in thumb:
                self.assertTrue(img["src"].endswith("/assets/report-400.webp"))
                self.assertEqual(
                    [img[x] for x in ("width", "height", "loading", "decoding")],
                    ["40", "40", "lazy", "async"],
                )
            self.assertContains(
                response, reverse(f"admin:engine_{name}_change", args=[record.pk])
            )
            self.assertContains(
                response, reverse("admin:engine_asset_change", args=[photo.pk])
            )
            self.assertNotContains(response, "assets/original.jpg")
            self.assertNotContains(response, "assets/source.pdf")
            if name == "assetmetadata":
                self.assertContains(response, "Camera &lt;test&gt;")
                self.assertContains(response, "River Office")
        AssetRendition.objects.filter(width=400).delete()
        for name in ("assetmetadata", "assetrendition"):
            missing = self.client.get(reverse(f"admin:engine_{name}_changelist"))
            self.assertFalse(
                BeautifulSoup(missing.content, "html.parser").select(
                    "#result_list img.mk-report-thumb"
                )
            )

    def test_editor_query_budget(self):
        # The creation signal already captured version one.
        PostRevision.objects.filter(post=self.post).delete()
        PostRevision.objects.bulk_create(
            [
                PostRevision(
                    post=self.post,
                    created_by=self.editor,
                    version=i + 1,
                    content_markdown="notes " * 2000,
                )
                for i in range(100)
            ]
        )
        sources = Source.objects.bulk_create(
            [Source(title=f"Survey {i}", citation_key=f"local{i}") for i in range(100)]
        )
        PostCitation.objects.bulk_create(
            [
                PostCitation(source=source, post=self.post, position=i)
                for i, source in enumerate(sources, 1)
            ]
        )
        self.client.get(self.url)
        with CaptureQueriesContext(connection) as queries:
            response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertLess(len(queries), 35)

    def test_credentials(self):
        settings = SiteSettings.load()
        settings.zotero_api_key = "original-sample-value"
        settings.save()
        url = reverse("admin:engine_sitesettings_change", args=[1])
        response = self.client.get(url)
        self.assertNotContains(response, "original-sample-value")
        form = response.context["adminform"].form
        data = {
            k: v for k, v in form.initial.items() if k in form.fields and v is not None
        }
        for additions, value in [
            ({}, "original-sample-value"),
            ({"replacement_key": "new-sample-value"}, "new-sample-value"),
            ({"remove_key": "on"}, ""),
        ]:
            response = self.client.post(url, {**data, **additions, "_save": 1})
            self.assertEqual(
                response.status_code,
                302,
                BeautifulSoup(response.content.decode(), "html.parser").select(
                    ".errorlist"
                ),
            )
            settings.refresh_from_db()
            self.assertEqual(settings.zotero_api_key, value)
        viewer = self.viewer("sitesettings")
        settings.zotero_api_key = "read-only-sample"
        settings.save()
        self.client.force_login(viewer)
        response = self.client.get(url)
        self.assertNotContains(response, "read-only-sample")
        self.assertNotContains(response, "replacement_key")

    def viewer(self, *models):
        viewer = get_user_model().objects.create_user(
            username="observer", is_staff=True
        )
        viewer.user_permissions.add(
            *Permission.objects.filter(
                content_type__app_label="engine",
                codename__in=["view_" + m for m in models],
            )
        )
        return viewer

    def test_read_only_actions(self):
        self.client.force_login(self.viewer("post", "source", "asset", "tag"))
        for kind in ("post", "source", "asset", "tag"):
            url = reverse(f"admin:engine_{kind}_changelist")
            response = self.client.get(url)
            self.assertEqual(response.status_code, 200)
            form = response.context["action_form"]
            if form:
                for name, label in form.fields["action"].choices:
                    self.assertTrue(
                        not name
                        or name.startswith("export_")
                        or name == "usage_report",
                        label,
                    )
        for name in ("publish_selected", "soft_delete_selected"):
            self.client.post(
                reverse("admin:engine_post_changelist"),
                {"action": name, "index": "0", "_selected_action": [self.post.pk]},
            )
        self.post.refresh_from_db()
        self.assertFalse(self.post.is_deleted)
        self.assertEqual(self.post.status, "draft")

    def test_first_import(self):
        source = Source.objects.create(
            title="Hand edited", citation_key="atlas", zotero_key="A", note="Keep"
        )
        stats = {}
        import_existing(
            source, {"title": "External title", "publisher": "Import"}, stats
        )
        source.refresh_from_db()
        self.assertEqual(source.title, "Hand edited")
        self.assertEqual(source.note, "Keep")
        self.assertTrue(ZoteroProposal.objects.filter(source=source).exists())
        self.assertEqual(stats["conflicts"], 1)

    def trash(self, key):
        return Asset.all_objects.bulk_create(
            [
                Asset(
                    key=key,
                    title=key,
                    is_deleted=True,
                    deleted_at=timezone.now() - timedelta(days=45),
                    file="assets/" + key + ".png",
                )
            ]
        )[0]

    def test_shared_cleanup(self):
        for key in ("current", "historic", "page", "working", "available"):
            self.trash(key)
        active = Asset.all_objects.bulk_create([Asset(key="active", title="Live")])[0]
        Post.objects.filter(pk=self.post.pk).update(
            content_markdown="![map](@asset:current)"
        )
        PostRevision.objects.create(
            post=self.post, version=100, content_markdown="[img](@historic)"
        )
        Page.objects.bulk_create(
            [Page(title="Notes", slug="notes", content="![image](@asset:page)")]
        )
        PostWorkingCopy.objects.create(
            post=self.post, fields={"content_markdown": ["![img](@asset:working)"]}
        )
        self.assertEqual(
            list(candidates(30)[0].values_list("key", flat=True)), ["available"]
        )
        out = StringIO()
        call_command("cleanup_assets", "--unused-assets", "--dry-run", stdout=out)
        self.assertIn("1 eligible", out.getvalue())
        with patch("django.core.files.storage.default_storage.delete") as delete:
            with self.captureOnCommitCallbacks(execute=True):
                result = cleanup_orphaned_assets.run(delete_files=True)
            self.assertEqual(result["unused_assets"]["deleted"], 1)
            delete.assert_called_once_with("assets/available.png")
        call_command("cleanup_assets", "--unused-assets", stdout=out)
        self.assertEqual(Asset.all_objects.count(), 5)
        self.assertTrue(Asset.objects.filter(pk=active.pk).exists())

    def test_recheck_confirmation(self):
        url = reverse("admin:engine_asset_cleanup")
        self.trash("first")
        data = {"cleanup_unused": "on", "action": "preview", "days_old": "30"}
        token = self.client.post(url, data).context["review"]
        self.trash("second")
        self.client.post(url, {**data, "action": "cleanup", "review": token})
        self.assertEqual(Asset.all_objects.count(), 2)
        fresh = self.client.post(url, data).context["review"]
        self.client.post(url, {**data, "action": "cleanup", "review": fresh})
        self.assertEqual(Asset.all_objects.count(), 0)

    def test_publish_workflow(self):
        source = Source.objects.create(
            title="River records",
            citation_key="water",
            authors=[{"family": "Rivera"}],
            issued_date={"date-parts": [[2022]]},
        )
        buf = BytesIO()
        Image.new("RGB", (64, 32), "blue").save(buf, format="PNG")
        image = SimpleUploadedFile("river.png", buf.getvalue(), "image/png")
        uploaded = self.client.post(
            reverse("admin:engine_post_upload_asset"),
            {"object_id": self.post.pk, "file": image},
        ).json()
        key = uploaded["key"]
        alt = "A blue river"
        self.assertEqual(
            self.client.post(
                reverse("admin:engine_post_update_asset"), {"key": key, "alt_text": alt}
            ).status_code,
            200,
        )
        file = SourceFile.objects.create(
            source=source,
            file=SimpleUploadedFile(
                "reading.pdf", b"%PDF-1.4\n%%EOF", "application/pdf"
            ),
        )
        self.assertFalse(file.is_public)
        public = Client()
        self.assertEqual(public.get(file.get_absolute_url()).status_code, 404)
        self.assertEqual(self.client.get(file.get_absolute_url()).status_code, 200)
        body = f"## River study\n\nSee [@water, p. 42].\n\n![{alt}](@asset:{key})"
        fields = self.fields()
        preview = self.client.post(
            reverse("admin:engine_post_preview_markdown"),
            {
                **fields,
                "object_id": self.post.pk,
                "editor_preview": "1",
                "content": body,
            },
        ).json()
        self.assertIn('id="references"', preview["html"])
        self.assertIn(alt, preview["html"])
        fields.update(
            content_markdown=body,
            status="scheduled",
            research_review="on",
            evidence_note="Survey register",
            published_at_0="2035-01-05",
            published_at_1="09:00:00",
            _continue=1,
        )
        response = self.client.post(self.url, fields)
        self.assertEqual(
            response.status_code,
            302,
            BeautifulSoup(response.content.decode(), "html.parser").select(
                ".errorlist"
            ),
        )
        settings = SiteSettings.load()
        settings.enable_scheduled_publishing = True
        settings.save()
        self.assertEqual(publish_scheduled_posts.run()["published"], 0)
        Post.objects.filter(pk=self.post.pk).update(
            published_at=timezone.now() - timedelta(minutes=1)
        )
        self.assertEqual(publish_scheduled_posts.run()["published"], 1)
        self.assertTrue(update_post_derived_content.run(self.post.pk)["success"])
        self.assertTrue(self.post.citations.filter(source=source).exists())
        self.assertEqual(public.get(file.get_absolute_url()).status_code, 404)
        self.assertEqual(
            self.client.post(
                self.url, {**self.fields(), "title": "Next edition", "_continue": "1"}
            ).status_code,
            302,
        )
        self.assertTrue(PostWorkingCopy.objects.filter(post=self.post).exists())
        self.post.refresh_from_db()
        self.assertEqual(self.post.title, "Review")
        self.assertEqual(
            self.client.post(
                self.url, {**self.fields(), "_apply_post": "1"}
            ).status_code,
            302,
        )
        self.post.refresh_from_db()
        self.assertEqual(self.post.title, "Next edition")
