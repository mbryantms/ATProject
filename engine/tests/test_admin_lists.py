"""List semantics, scoped recovery, and direct links in Studio."""

from bs4 import BeautifulSoup
from django.contrib import admin
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django_celery_beat.models import IntervalSchedule, PeriodicTask

from engine.models import (
    Asset,
    AssetCollection,
    InternalLink,
    Page,
    PageWorkingCopy,
    Post,
    PostCitation,
    PostWorkingCopy,
    RenderFailure,
    Source,
    Tag,
    ZoteroProposal,
)


class StudioListTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.editor = get_user_model().objects.create_superuser(username="editor")
        cls.post = Post.objects.create(
            title="Survey", author=cls.editor, content_markdown="Draft"
        )
        cls.source = Source.objects.create(title="Coastal atlas", citation_key="atlas")
        cls.asset = Asset.objects.create(
            title="Survey map", key="map", asset_type="image", status="ready"
        )

    def setUp(self):
        self.client.force_login(self.editor)

    def table(self, model, **params):
        path = reverse(
            "admin:" + model._meta.label_lower.replace(".", "_") + "_changelist"
        )
        response = self.client.get(path, params)
        self.assertEqual(response.status_code, 200)
        return BeautifulSoup(response.content, "html.parser").select_one("#result_list")

    def test_trash_separate_and_recoverable(self):
        for item in (self.source, self.post, self.asset):
            model = type(item)
            with self.subTest(model=model):
                model.all_objects.filter(pk=item.pk).update(is_deleted=True)
                self.assertIsNone(self.table(model))
                self.assertIsNone(self.table(model, is_deleted__exact="0"))
                self.assertIsNone(self.table(model, _popup="1", is_deleted__exact="1"))
                trash = self.table(model, is_deleted__exact="1")
                self.assertIn("In trash", trash.get_text())
                self.assertFalse(trash.select("[data-clipboard-text]"))
                url = reverse("admin:engine_" + model._meta.model_name + "_changelist")
                payload = {"action": "restore_selected", "_selected_action": [item.pk]}
                path = url + "?is_deleted__exact=1"
                preview = self.client.post(path, payload)
                self.assertFalse(model.objects.filter(pk=item.pk).exists())
                self.assertContains(preview, "Confirm restore")
                self.client.post(path, {**payload, "review": preview.context["token"]})
                self.assertTrue(model.objects.filter(pk=item.pk).exists())

    def test_sources_copy_counts_filters_and_merge(self):
        PostCitation.objects.create(post=self.post, source=self.source)
        ZoteroProposal.objects.create(source=self.source, incoming={})
        table = self.table(Source, cited="yes", _facets="1")
        self.assertEqual(
            table.select_one("tbody th a").get_text(" ", strip=True),
            "Coastal atlas Zotero conflict",
        )
        self.assertEqual(
            table.select_one("[data-clipboard-text]")["data-clipboard-text"], "[@atlas]"
        )
        self.assertEqual(table.select_one(".field-cited_count_display").get_text(), "1")
        self.assertFalse(table.select(".column-is_deleted, .column-created_at"))
        Post.all_objects.filter(pk=self.post.pk).update(is_deleted=True)
        self.assertIsNone(self.table(Source, cited="yes"))
        self.assertEqual(
            self.table(Source, cited="no")
            .select_one(".field-cited_count_display")
            .get_text(),
            "0",
        )
        retired = Source.objects.create(
            title="Old atlas",
            citation_key="old",
            is_deleted=True,
            merged_into=self.source,
        )
        self.assertIn("Merged", self.table(Source, is_deleted__exact="1").get_text())
        self.client.post(
            reverse("admin:engine_source_changelist") + "?is_deleted__exact=1",
            {
                "action": "restore_selected",
                "index": "0",
                "_selected_action": [retired.pk],
            },
        )
        self.assertFalse(Source.objects.filter(pk=retired.pk).exists())

    def test_editorial_states(self):
        page = Page.objects.create(slug="index", is_active=False)
        self.assertIn("Inactive", self.table(Page).get_text())
        for model, copy in (
            (Post, PostWorkingCopy.objects.create(post=self.post, base="one")),
            (Page, PageWorkingCopy.objects.create(page=page, base="two")),
        ):
            table = self.table(model)
            self.assertIn("Working copy", table.get_text())
            self.assertFalse(table.select(".column-show_toc"))
            row = (
                admin.site.get_model_admin(model)
                .get_queryset(self.client.get("/manage/").wsgi_request)
                .get(pk=copy.pk)
            )
            self.assertEqual(row._last_edit, copy.updated_at)
        self.post.refresh_from_db()
        RenderFailure.objects.create(
            post=self.post, generation=self.post.render_generation, reason="Example"
        )
        self.assertIn("Render failed", self.table(Post).get_text())

    def test_media_and_schedule(self):
        Asset.objects.filter(pk=self.asset.pk).update(file="assets/large.jpg")
        collection = AssetCollection.objects.create(
            name="Maps", user=self.editor, cover_asset=self.asset
        )
        collection.assets.add(self.asset)
        media = self.table(Asset)
        self.assertIn("Alt text", media.get_text())
        self.assertEqual(
            media.select_one("[data-clipboard-text]")["data-clipboard-text"],
            "@asset:map",
        )
        self.assertNotIn("large.jpg", str(media))
        self.assertNotIn("large.jpg", str(self.table(AssetCollection)))
        timer = IntervalSchedule.objects.create(every=3, period="hours")
        PeriodicTask.objects.create(
            name="Example schedule", task="example", enabled=False, interval=timer
        )
        tasks = self.table(PeriodicTask)
        self.assertIn("Disabled", tasks.get_text())
        self.assertIn("Repeating", tasks.get_text())
        self.assertNotIn("column-interval", str(tasks))

    def test_links_and_counts(self):
        other = Post.objects.create(
            title="Other", author=self.editor, content_markdown="Draft"
        )
        InternalLink.objects.create(source_post=self.post, target_post=other)
        links = self.table(InternalLink).select("tbody a")
        self.assertEqual([x.get_text() for x in links], ["Survey", "Other", "1"])
        tag = Tag.objects.create(name="Maps", is_active=False)
        self.post.tags.add(tag)
        other.tags.add(tag)
        Post.all_objects.filter(pk=other.pk).update(is_deleted=True)
        tags = self.table(Tag)
        self.assertIn("Inactive", tags.get_text())
        self.assertEqual(tags.select_one(".field-post_count").get_text(), "1")

    def test_registered_lists(self):
        for model in admin.site._registry:
            with self.subTest(list=model._meta.label):
                table = self.table(model)
                if table:
                    self.assertFalse(
                        table.select('img[src*="icon-no.svg"],img[src*="icon-yes.svg"]')
                    )
