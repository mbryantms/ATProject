"""Integration tests for reviewed operations in the staff workspace."""

from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse

from engine.bibliography.zotero_sync import import_existing, track_sync
from engine.markdown.lint import _lint_citations
from engine.markdown.postprocessors.citation_renderer import citation_renderer
from engine.models import (
    Asset,
    Category,
    EditorRecovery,
    Page,
    Post,
    PostCitation,
    RenderFailure,
    SavedQueue,
    Source,
    SourceFile,
    SyncRun,
    Tag,
    ZoteroProposal,
)


class OperationsTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = get_user_model().objects.create_superuser(
            username="editor", password="x"
        )
        cls.author = get_user_model().objects.create_user(
            username="writer", is_staff=True
        )
        cls.post = Post.objects.create(
            author=cls.user,
            title="Test article",
            slug="article",
            content_markdown="Read [@river].",
        )
        cls.source = Source.objects.create(
            title="River", citation_key="river", note="Private", doi="10.1111/abc"
        )

    def setUp(self):
        self.client.force_login(self.user)

    def review(self, kind, action, items, **options):
        self.url = reverse(f"admin:engine_{kind}_changelist")
        self.data = {
            "action": action,
            "_selected_action": [r.pk for r in items],
            "keep": items[0].pk,
            **options,
        }
        response = self.client.post(self.url, {**self.data, "preview": "1"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["blockers"], [])
        self.data.update(confirm="1", token=response.context["token"])
        return response

    def confirm(self):
        result = self.client.post(self.url, self.data)
        if result.status_code == 200:
            self.fail(result.context["blockers"])
        self.assertEqual(result.status_code, 302)

    def test_rename(self):
        Page.objects.create(title="Notes", slug="notes", content="See [@river].")
        response = self.review("source", "rename_key", [self.source], key="river2")
        self.assertContains(response, "Test article")
        self.assertContains(response, "Notes")
        self.confirm()
        self.source.refresh_from_db()
        self.assertEqual(self.source.citation_key, "river2")
        self.assertEqual(_lint_citations("[@river]"), [])
        html = citation_renderer("%%CITE:river%%", {})
        self.assertIn("river2", html)
        with self.assertRaises(ValidationError):
            Source.objects.create(title="Reserved", citation_key="river")

    def test_retiring_annotation_in_saved_form_blocks_merge(self):
        old = Source.objects.create(title="Old", citation_key="former")
        citation = PostCitation.objects.create(post=self.post, source=old, position=1)
        EditorRecovery.objects.create(
            editor=self.user,
            kind="post",
            post=self.post,
            fields={"citations-0-id": [str(citation.pk)]},
        )
        response = self.client.post(
            reverse("admin:engine_source_changelist"),
            {
                "action": "merge_sources",
                "_selected_action": [old.pk, self.source.pk],
                "keep": self.source.pk,
                "preview": "1",
            },
        )
        self.assertContains(response, "saved working copy")

    def test_stale(self):
        self.review("source", "rename_key", [self.source], key="river2")
        self.source.title = "New title"
        self.source.save()
        self.assertContains(self.client.post(self.url, self.data), "impact changed")
        self.assertFalse(self.source.former_keys.exists())

    def test_merge(self):
        old = Source.objects.create(
            title="Survey", citation_key="survey", doi="https://doi.org/10.1111/ABC"
        )
        url = reverse("admin:engine_source_changelist")
        self.assertContains(
            self.client.get(reverse("admin:desk_duplicates")), "10.1111/abc"
        )
        response = self.client.get(url, {"review": "duplicates"})
        self.assertEqual(response.context["cl"].result_count, 2)
        for s in (self.source, old):
            PostCitation.objects.create(
                post=self.post, source=s, position=1, annotation=s.title
            )
        f = SourceFile.objects.bulk_create(
            [SourceFile(source=old, file="research/file.pdf", is_public=True)]
        )[0]
        self.review("source", "merge_sources", [self.source, old])
        self.confirm()
        self.assertEqual(PostCitation.objects.get().annotation, "River\n\nSurvey")
        f.refresh_from_db()
        self.assertFalse(f.is_public)
        self.assertEqual(f.source, self.source)
        self.assertEqual(self.source.former_keys.get().key, "survey")
        self.client.post(
            url, {"action": "restore_selected", "_selected_action": [old.pk]}
        )
        self.assertFalse(Source.objects.filter(pk=old.pk).exists())

    def test_topics(self):
        for model, kind in [(Tag, "tag"), (Category, "category")]:
            new = model.objects.create(name="River")
            old = model.objects.create(name="Shore")
            sub = model.objects.create(name="Trees", parent=old)
            membership = self.post.tags if kind == "tag" else self.post.categories
            membership.add(old, new)
            self.review(kind, "merge_topics", [new, old])
            self.confirm()
            sub.refresh_from_db()
            self.assertEqual(sub.parent, new)
            self.assertEqual(membership.count(), 1)
            self.assertRedirects(
                self.client.get(old.get_absolute_url()),
                new.get_absolute_url(),
                status_code=301,
                fetch_redirect_response=False,
            )
            with self.assertRaises(ValidationError):
                model(name="Reuse", slug=old.slug).full_clean()
            new.parent = sub
            with self.assertRaises(ValidationError):
                new.clean()

    def test_saved_draft_blocks_merge(self):
        old = Tag.objects.create(name="Old")
        new = Tag.objects.create(name="New")
        EditorRecovery.objects.create(
            editor=self.user,
            kind="post",
            post=self.post,
            fields={"tags": [str(old.pk)]},
        )
        response = self.client.post(
            reverse("admin:engine_tag_changelist"),
            {
                "action": "merge_topics",
                "_selected_action": [old.pk, new.pk],
                "keep": new.pk,
                "preview": "1",
            },
        )
        self.assertContains(response, "saved working copy")

    def test_queue(self):
        url = reverse("admin:desk_queues")
        self.client.post(
            url,
            {
                "model": "post",
                "query": "editorial=mine&p=3&_popup=1",
                "name": "My queue",
            },
        )
        row = SavedQueue.objects.get()
        self.assertEqual(row.query, "editorial=mine")
        self.assertContains(self.client.get(reverse("admin:index")), "My queue")
        self.client.force_login(self.author)
        self.assertEqual(self.client.post(url, {"remove": row.pk}).status_code, 404)
        for view in ("sync", "renders", "archive"):
            self.assertEqual(
                self.client.get(reverse("admin:desk_" + view)).status_code, 403
            )

    def test_review_sync(self):
        s = self.source
        s.zotero_key = "EXAMPLE"
        s.zotero_raw = {"title": "Original"}
        s.save()
        with track_sync("test") as counts:
            import_existing(
                s, {"title": "Incoming", "publisher": "House", "note": "ignore"}, counts
            )
        self.assertEqual(SyncRun.objects.get().counts["conflicts"], 1)
        s.refresh_from_db()
        self.assertEqual(s.title, "River")
        url = reverse("admin:desk_sync")
        response = self.client.get(url)
        self.assertContains(response, "Incoming")
        data = {
            "source": s.pk,
            "take": ["publisher", "note"],
            "token": response.context["rows"][0].token,
        }
        self.assertEqual(self.client.post(url, data).status_code, 302)
        s.refresh_from_db()
        self.assertEqual((s.title, s.publisher, s.note), ("River", "House", "Private"))
        self.assertFalse(ZoteroProposal.objects.exists())
        import_existing(s, s.zotero_raw, {})
        s.refresh_from_db()
        self.assertEqual(s.title, "River")

    def test_archive(self):
        f = SourceFile.objects.bulk_create(
            [
                SourceFile(
                    source=self.source,
                    file="research/file.pdf",
                    is_public=True,
                    sha256="a" * 64,
                    size=123,
                )
            ]
        )[0]
        url = reverse("admin:desk_archive")
        response = self.client.get(url)
        self.assertContains(response, "Waiting for public citation")
        self.client.post(
            url, {"file": f.pk, "token": response.context["rows"][0].token}
        )
        f.refresh_from_db()
        self.assertFalse(f.is_public)

    def test_media(self):
        assets = Asset.objects.bulk_create(
            [
                Asset(
                    key="map",
                    title="Map",
                    asset_type="image",
                    credit="Existing",
                    uploaded_by=self.user,
                ),
                Asset(
                    key="map2",
                    title="Second",
                    asset_type="image",
                    uploaded_by=self.user,
                ),
            ]
        )
        Post.objects.filter(pk=self.post.pk).update(
            content_markdown="![Map](@asset:map)"
        )
        url = reverse("admin:engine_asset_changelist")
        data = {"_selected_action": [a.pk for a in assets]}
        self.assertContains(
            self.client.post(url, {**data, "action": "usage_report"}), "inline alt"
        )
        self.assertEqual(
            self.client.get(url, {"quality": "alt"}).context["cl"].result_count, 2
        )
        self.client.post(
            url,
            {
                **data,
                "action": "bulk_edit_assets",
                "apply": "1",
                "tag_mode": "skip",
                "credit": "Second",
                "fill_blanks": "on",
            },
        )
        self.assertEqual(
            set(Asset.objects.values_list("credit", flat=True)), {"Existing", "Second"}
        )

    @patch("engine.tasks.update_post_derived_content.delay")
    def test_retry(self, delay):
        self.post.refresh_from_db()
        failure = RenderFailure.objects.create(
            post=self.post,
            generation=self.post.render_generation,
            reason="ExampleError",
        )
        url = reverse("admin:desk_renders")
        self.assertContains(self.client.get(url), "ExampleError")
        for generation in [
            failure.generation + 1,
            failure.generation,
            failure.generation,
        ]:
            self.client.post(url, {"post": self.post.pk, "generation": generation})
        delay.assert_called_once_with(self.post.pk)

    def test_internal_links_and_hierarchy(self):
        from engine.models import PostSlugHistory

        PostSlugHistory.objects.create(old_slug="older", post=self.post)
        Post.objects.filter(pk=self.post.pk).update(
            content_markdown="[ok](/posts/older/) [missing](/posts/gone/) `[example](/posts/example/)`"
        )
        result = self.client.get(reverse("admin:desk_links"))
        self.assertContains(result, "/posts/gone/")
        self.assertNotContains(result, "/posts/older/")
        self.assertNotContains(result, "/posts/example/")
        parent = Category.objects.create(name="River")
        Category.objects.create(name="Delta", parent=parent)
        self.assertContains(
            self.client.get(reverse("admin:desk_topics"), {"kind": "category"}),
            "· Delta",
        )
        self.client.post(
            reverse("admin:engine_category_change", args=[parent.pk]),
            {
                "name": "River",
                "slug": "rivers",
                "description": "",
                "parent": "",
                "_save": "Save",
            },
        )
        self.assertRedirects(
            self.client.get("/categories/river/"),
            "/categories/rivers/",
            status_code=301,
            fetch_redirect_response=False,
        )

    def test_render_failure_is_removed_on_success(self):
        from engine.tasks import update_post_derived_content

        with patch(
            "engine.markdown.renderer.render_markdown",
            side_effect=ValueError("internal detail"),
        ):
            with self.assertRaises(ValueError):
                update_post_derived_content.run(self.post.pk)
        self.assertEqual(RenderFailure.objects.get().reason, "ValueError")
        with patch(
            "engine.markdown.renderer.render_markdown", return_value="<p>Rendered</p>"
        ):
            update_post_derived_content.run(self.post.pk)
        self.assertFalse(RenderFailure.objects.exists())

    def test_stale_proposal(self):
        s = self.source
        s.zotero_raw = {"title": "Original"}
        s.zotero_key = "Z3"
        s.save()
        import_existing(s, {"title": "Remote"}, {})
        url = reverse("admin:desk_sync")
        token = self.client.get(url).context["rows"][0].token
        s.title = "Local edit"
        s.save()
        self.client.post(url, {"source": s.pk, "take": ["title"], "token": token})
        s.refresh_from_db()
        self.assertEqual(s.title, "Local edit")
        self.assertTrue(ZoteroProposal.objects.exists())
