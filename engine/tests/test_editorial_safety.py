"""Regressions using the real admin form with full inline management data."""

from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from engine.models import (
    Asset,
    Page,
    Post,
    PostAsset,
    PostSlugHistory,
    PostWorkingCopy,
    SiteSettings,
)
from engine.models.post import DiscardedCopy
from engine.tasks import publish_scheduled_posts

from . import test_admin_desk


class EditorialSafetyTests(TestCase):
    fields = test_admin_desk.DeskTests.fields

    def setUp(self):
        self.editor = get_user_model().objects.create_superuser(username="desk")
        self.client.force_login(self.editor)
        self.post = Post.objects.create(
            title="Live",
            author=self.editor,
            status="published",
            content_markdown="Body",
        )
        self.url = reverse("admin:engine_post_change", args=[self.post.pk])
        self.asset = Asset.objects.create(
            title="Survey",
            key="survey",
            asset_type="image",
            alt_text="Chart",
            status="ready",
        )

    def submit(self, data, code=302):
        response = self.client.post(self.url, data)
        self.assertEqual(
            response.status_code,
            code,
            response.context["adminform"].form.errors
            if response.status_code == 200
            else response.status_code,
        )
        return response

    def test_implicit_submit_preserves_copy_and_discard_is_reversible(self):
        self.submit({**self.fields(), "title": "Shared"})
        self.assertNotContains(self.client.get(self.url), 'name="_discard_copy"')
        self.submit({**self.fields(), "title": "Revised"})
        self.assertEqual(self.fields()["title"], "Revised")
        self.submit({**self.fields(), "_discard_copy": "1"})
        self.assertEqual(self.fields()["title"], "Live")
        backup = DiscardedCopy.objects.get(post=self.post)
        self.assertEqual(
            self.fields(params={"resume_copy": backup.updated_at.isoformat()})["title"],
            "Revised",
        )

    def test_noop_bulk_action_keeps_token(self):
        self.submit({**self.fields(), "title": "Shared"})
        token = self.fields()["_desk_version"]
        self.client.post(
            reverse("admin:engine_post_changelist"),
            {
                "action": "unfeature_selected",
                "index": 0,
                "_selected_action": [self.post.pk],
            },
        )
        self.assertEqual(self.fields()["_desk_version"], token)
        self.submit({**self.fields(), "_apply_post": "1"})

    def test_slug_reserved(self):
        trashed = Post.objects.create(
            title="Old", author=self.editor, slug="old", content_markdown="Old"
        )
        Post.objects.filter(pk=trashed.pk).update(is_deleted=True)
        PostSlugHistory.objects.create(post=trashed, old_slug="before")
        for reserved in ("old", "before"):
            response = self.submit(
                {**self.fields(), "slug": reserved, "_apply_post": "1"}, 200
            )
            self.assertContains(response, reserved + "-2")
            self.assertIn("slug", response.context["adminform"].form.errors)

    def test_publish_now_or_schedule(self):
        Post.objects.filter(pk=self.post.pk).update(status="draft", published_at=None)
        data = {
            **self.fields(),
            "_continue": "1",
            "published_at_0": "",
            "published_at_1": "",
        }
        response = self.submit({**data, "status": "scheduled"}, 200)
        self.assertContains(response, "Choose a future date")
        self.assertNotContains(response, "published_or_scheduled_requires")
        self.submit({**data, "status": "published"})
        self.post.refresh_from_db()
        self.assertIsNotNone(self.post.published_at)
        self.assertEqual(self.post.published_by, self.editor)

    def test_new_inline_validates_and_removal_rename_fail(self):
        data = {
            **self.fields(),
            "post_assets-0-asset": self.asset.pk,
            "post_assets-0-order": "0",
            "post_assets-0-alias": "shore",
            "research_review": "on",
            "evidence_note": "Map",
            "content_markdown": "![Map](@shore)",
            "_apply_post": "1",
        }
        preview = self.client.post(
            reverse("admin:engine_post_preview_markdown"),
            {
                **data,
                "object_id": self.post.pk,
                "content": data["content_markdown"],
                "editor_preview": "1",
            },
        ).json()
        self.assertFalse(any("Unresolved" in msg for msg in preview["lint"]))
        self.submit(data)
        self.assertEqual(self.post.post_assets.get().alias, "shore")
        for patch in [{"post_assets-0-DELETE": "on"}, {"post_assets-0-alias": "wrong"}]:
            response = self.submit({**self.fields(), **patch, "_apply_post": "1"}, 200)
            self.assertContains(response, "@shore")
            self.assertEqual(self.post.post_assets.get().alias, "shore")
        replacement = Asset.objects.create(
            title="Different", asset_type="image", alt_text="new map"
        )
        self.submit(
            {**self.fields(), "post_assets-0-asset": replacement.pk, "_apply_post": "1"}
        )
        self.assertEqual(self.post.post_assets.get().asset_id, replacement.pk)

    def test_attach_staged_for_live_owner(self):
        result = self.client.post(
            reverse("admin:engine_post_attach_asset"),
            {"key": self.asset.key, "object_id": self.post.pk},
        ).json()
        self.assertTrue(result["staged"])
        self.assertEqual(result["asset_id"], self.asset.pk)
        self.assertFalse(PostAsset.objects.exists())
        self.submit(
            {
                **self.fields(),
                "post_assets-0-asset": self.asset.pk,
                "post_assets-0-order": "0",
                "_continue": "1",
            }
        )
        self.assertFalse(PostAsset.objects.exists())
        self.submit({**self.fields(), "_apply_post": "1"})
        self.assertTrue(PostAsset.objects.exists())

    def test_shared_metadata_errors_are_atomic(self):
        url = reverse("admin:engine_post_update_asset")
        for patch in [{"alt_text": ""}, {"title": "x" * 400}, {"alt_text": "x" * 300}]:
            self.assertEqual(
                self.client.post(
                    url, {"key": self.asset.key, "caption": "pending", **patch}
                ).status_code,
                400,
            )
        self.asset.refresh_from_db()
        self.assertFalse(self.asset.caption)

    def test_scheduled_restore_and_retry(self):
        settings = SiteSettings.load()
        settings.enable_scheduled_publishing = True
        settings.save()
        due = timezone.now() - timedelta(minutes=1)
        Post.objects.filter(pk=self.post.pk).update(
            status="scheduled",
            scheduled_by=self.editor,
            published_at=due,
            research_review=True,
            evidence_note="note",
        )
        revision = self.post.revisions.create(
            version=10, content_markdown="See [@unknownref]."
        )
        self.client.post(
            reverse(
                "admin:engine_post_revision_restore", args=[self.post.pk, revision.pk]
            )
        )
        self.assertTrue(PostWorkingCopy.objects.exists())
        self.submit({**self.fields(), "_apply_post": "1"}, 200)
        self.post.refresh_from_db()
        self.assertEqual(self.post.content_markdown, "Body")
        self.assertEqual(self.post.status, "scheduled")
        Post.objects.filter(pk=self.post.pk).update(
            content_markdown=revision.content_markdown
        )
        self.assertEqual(publish_scheduled_posts.run()["blocked"], 1)
        self.assertTrue(
            Post.schedule_queue(Post.objects.all(), "blocked", True).exists()
        )
        self.assertContains(self.client.get(self.url), "Blocked")
        Post.objects.filter(pk=self.post.pk).update(content_markdown="Valid again")
        self.assertEqual(
            publish_scheduled_posts.run(post_ids=[self.post.pk])["published"], 1
        )
        self.post.refresh_from_db()
        self.assertEqual(self.post.published_by, self.editor)
        self.assertIsNotNone(self.post.automatic_publication)
        self.assertFalse(self.post.schedule_problem)

    def test_page_placement_and_dormant_fields(self):
        data = self.fields()
        self.assertNotIn("allow_comments", data)
        self.assertNotIn("rating", data)
        page = Page.objects.create(slug="draft", is_active=False)
        url = reverse("admin:engine_page_change", args=[page.pk])
        data = {**self.fields(url), "is_active": "on", "_continue": "1"}
        self.assertContains(self.client.post(url, data), "Choose home-intro")
        self.assertEqual(
            self.client.post(url, {**data, "slug": "about"}).status_code, 302
        )
