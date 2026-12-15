"""Trash uses the same versioned, reversible operation on detail and list pages."""

from django.contrib.admin.models import LogEntry
from django.contrib.auth.models import Permission, User
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from engine.models import Asset, InternalLink, Post, PostCitation, Source, SourceFile


class TrashTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.editor = User.objects.create_superuser(username="review")
        cls.post = Post.objects.create(
            title="History",
            author=cls.editor,
            content_markdown="Example",
            status="published",
            published_at=timezone.now(),
        )
        cls.delete_url = reverse("admin:engine_post_delete", args=[cls.post.pk])

    def setUp(self):
        self.client.force_login(self.editor)

    def bulk(self, item, restore=False):
        path = reverse("admin:engine_" + item._meta.model_name + "_changelist")
        if restore:
            path += "?is_deleted__exact=1"
        data = {
            "action": "restore_selected" if restore else "soft_delete_selected",
            "_selected_action": [item.pk],
        }
        review = self.client.post(path, data)
        self.assertEqual(review.status_code, 200)
        result = self.client.post(path, {**data, "review": review.context["token"]})
        self.assertEqual(result.status_code, 302)
        item.refresh_from_db()

    def test_recover_article_as_draft_and_keep_revisions(self):
        other = Post.objects.create(title="Link", author=self.editor)
        link = InternalLink.objects.create(source_post=other, target_post=self.post)
        before = self.post.revisions.count()
        review = self.client.get(self.delete_url)
        self.assertContains(review, "Incoming links 1")
        self.assertContains(review, "Confirm move to trash")
        self.client.post(self.delete_url, {"review": review.context["token"]})
        self.post.refresh_from_db()
        self.assertTrue(self.post.is_deleted)
        self.assertIsNotNone(self.post.deleted_at)
        self.assertContains(
            self.client.get(reverse("admin:engine_post_change", args=[self.post.pk])),
            "read-only in Trash",
        )
        self.assertTrue(InternalLink.objects.filter(pk=link.pk).exists())
        self.assertTrue(Post.objects.get(pk=other.pk).render_pending)
        self.bulk(self.post, True)
        self.assertEqual(self.post.status, "draft")
        self.assertIsNone(self.post.deleted_at)
        self.assertEqual(self.post.revisions.count(), before)
        self.assertEqual(
            LogEntry.objects.filter(
                user=self.editor, object_id=str(self.post.pk)
            ).count(),
            2,
        )

    def test_older_review_cannot_trash_edited_record(self):
        review = self.client.get(self.delete_url)
        Post.objects.filter(pk=self.post.pk).update(updated_at=timezone.now())
        r = self.client.post(self.delete_url, {"review": review.context["token"]})
        self.assertContains(r, "review expired")
        self.assertTrue(Post.objects.filter(pk=self.post.pk).exists())

    def test_change_permission_alone_cannot_trash(self):
        user = User.objects.create_user(username="writer", is_staff=True)
        user.user_permissions.add(
            *Permission.objects.filter(
                codename__in=["change_post", "change_asset", "change_source"]
            )
        )
        self.client.force_login(user)
        for item in (
            self.post,
            Asset.objects.create(title="Map", key="map", asset_type="image"),
            Source.objects.create(title="Atlas"),
        ):
            url = reverse(
                "admin:engine_" + item._meta.model_name + "_change", args=[item.pk]
            )
            self.assertNotContains(self.client.get(url), 'name="is_deleted"')
        self.assertEqual(
            self.client.post(self.delete_url, {"review": "x"}).status_code, 403
        )
        self.assertTrue(Post.objects.filter(pk=self.post.pk).exists())

    def test_restore_does_not_restore_file_approval_or_embed(self):
        source = Source.objects.create(title="Atlas")
        PostCitation.objects.create(source=source, post=self.post)
        file = SourceFile.objects.bulk_create(
            [SourceFile(source=source, file="research/atlas.pdf", is_public=True)]
        )[0]
        self.bulk(source)
        self.bulk(source, True)
        file.refresh_from_db()
        self.assertFalse(file.is_public)
        asset = Asset.objects.create(
            title="Map", key="map", asset_type="image", status="ready"
        )
        self.bulk(asset)
        self.bulk(asset, True)
        self.assertEqual(asset.status, "archived")
