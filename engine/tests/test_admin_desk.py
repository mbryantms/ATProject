"""Exercise the real rendered form, including Django inline management fields."""

from bs4 import BeautifulSoup
from django.contrib import admin
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from engine.models import (
    EditorRecovery,
    Page,
    PageWorkingCopy,
    Post,
    PostWorkingCopy,
    Source,
    Tag,
)


class DeskTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.editor = get_user_model().objects.create_superuser(
            username="editor", password="unused"
        )
        cls.post = Post.objects.create(
            title="Article",
            slug="article",
            author=cls.editor,
            status="published",
            published_at=timezone.now(),
            content_markdown="Live text",
        )
        cls.url = reverse("admin:engine_post_change", args=[cls.post.pk])
        cls.tag = Tag.objects.create(name="Archives", slug="archives")
        cls.source = Source.objects.create(
            title="Atlas",
            authors=[{"family": "Rivera"}],
            issued_date={"date-parts": [[1981]]},
        )

    def setUp(self):
        self.client.force_login(self.editor)

    def fields(self, url=None, params=None):
        html = BeautifulSoup(
            self.client.get(url or self.url, params).content, "html.parser"
        )
        result = {}
        for control in html.select("#post_form [name], #page_form [name]"):
            name = control["name"]
            kind = control.get("type")
            if (
                control.has_attr("disabled")
                or kind in ("submit", "button")
                or "__prefix__" in name
                or control.name == "button"
            ):
                continue
            if kind in ("checkbox", "radio") and not control.has_attr("checked"):
                continue
            if control.name == "select":
                options = control.select("option[selected]")
                if not options and not control.has_attr("multiple"):
                    options = control.select("option")[:1]
                result[name] = [o.get("value", o.text) for o in options]
            elif control.name == "textarea":
                result[name] = control.text.removeprefix("\n")
            else:
                result[name] = control.get("value", "on" if kind == "checkbox" else "")
        return result

    def test_save_resume_and_apply(self):
        data = self.fields()
        data.update(
            _continue="1",
            title="Revised title",
            content_markdown="Revised text",
            tags=[str(self.tag.pk)],
        )
        data.update(
            {
                "further_reading-TOTAL_FORMS": "1",
                "further_reading-0-source": str(self.source.pk),
                "further_reading-0-note": "See map",
                "further_reading-0-position": "1",
            }
        )
        self.assertRedirects(self.client.post(self.url, data), self.url)
        copy = PostWorkingCopy.objects.get(post=self.post)
        self.assertNotIn("csrfmiddlewaretoken", copy.fields)
        self.post.refresh_from_db()
        self.assertEqual(self.post.title, "Article")
        self.assertEqual(self.post.content_markdown, "Live text")
        self.assertFalse(self.post.tags.exists())
        self.assertFalse(self.post.further_reading.exists())
        self.assertContains(self.client.get(reverse("admin:index")), "Continue editing")
        resumed = self.fields()
        self.assertEqual(resumed["title"], "Revised title")
        self.assertEqual(resumed["content_markdown"], "Revised text")
        self.assertEqual(resumed["tags"], [str(self.tag.pk)])
        self.assertEqual(resumed["further_reading-0-note"], "See map")
        result = self.client.post(self.url, {**resumed, "_apply_post": "1"})
        self.assertEqual(
            result.status_code,
            302,
            BeautifulSoup(result.content.decode(), "html.parser").select(".errorlist"),
        )
        self.post.refresh_from_db()
        self.assertEqual(self.post.title, "Revised title")
        self.assertEqual(self.post.content_markdown, "Revised text")
        self.assertTrue(self.post.tags.filter(pk=self.tag.pk).exists())
        self.assertEqual(self.post.further_reading.get().note, "See map")
        self.assertFalse(PostWorkingCopy.objects.exists())

    def test_stale_and_discard(self):
        data = self.fields()
        self.client.post(self.url, {**data, "title": "First", "_continue": "1"})
        for action in ["_continue", "_apply_post", "_discard_copy"]:
            r = self.client.post(self.url, {**data, "title": "Old tab", action: "1"})
            self.assertContains(r, "Nothing was overwritten")
        self.assertEqual(self.fields()["title"], "First")
        self.client.post(self.url, {**self.fields(), "_discard_copy": "1"})
        self.assertFalse(PostWorkingCopy.objects.exists())
        self.assertEqual(self.fields()["title"], "Article")

    def test_invalid_copy_can_be_saved_but_not_applied(self):
        data = self.fields()
        data.update(research_review="on", evidence_note="", _continue="1")
        self.assertEqual(self.client.post(self.url, data).status_code, 302)
        self.assertContains(
            self.client.post(self.url, {**self.fields(), "_apply_post": "1"}),
            "Describe evidence",
        )
        self.assertTrue(PostWorkingCopy.objects.exists())
        self.post.refresh_from_db()
        self.assertFalse(self.post.research_review)

    def test_direct_draft_edit(self):
        Post.objects.filter(pk=self.post.pk).update(status="draft")
        self.assertEqual(
            self.client.post(
                self.url, {**self.fields(), "title": "Draft edit", "_continue": "1"}
            ).status_code,
            302,
        )
        self.assertEqual(Post.objects.get(pk=self.post.pk).title, "Draft edit")
        self.assertFalse(PostWorkingCopy.objects.exists())

    def test_restore_uses_copy_and_keeps_live_metadata(self):
        revision = self.post.revisions.create(
            version=33, content_markdown="Historic text"
        )
        url = reverse(
            "admin:engine_post_revision_restore", args=[self.post.pk, revision.pk]
        )
        self.assertRedirects(self.client.post(url), self.url)
        self.post.refresh_from_db()
        self.assertEqual(self.post.content_markdown, "Live text")
        data = self.fields()
        self.assertEqual(data["content_markdown"], "Historic text")
        self.assertEqual(data["title"], "Article")
        self.assertEqual(data["status"], ["published"])
        self.assertEqual(
            self.client.post(self.url, {**data, "_apply_post": "1"}).status_code, 302
        )
        self.post.refresh_from_db()
        self.assertEqual(self.post.content_markdown, "Historic text")

    def test_changed_post_blocks_saved_copy(self):
        self.client.post(self.url, {**self.fields(), "_continue": "1", "title": "Copy"})
        self.post.title = "Outside edit"
        self.post.save()
        response = self.client.post(self.url, {**self.fields(), "_apply_post": "1"})
        self.assertContains(response, "Nothing was overwritten")
        self.post.refresh_from_db()
        self.assertEqual(self.post.title, "Outside edit")
        self.assertTrue(PostWorkingCopy.objects.exists())

    def test_restricted_dashboard_and_form(self):
        guest = get_user_model().objects.create_user("cataloger", is_staff=True)
        guest.user_permissions.add(Permission.objects.get(codename="view_source"))
        self.client.force_login(guest)
        home = self.client.get(reverse("admin:index"))
        self.assertNotContains(home, "Recent posts")
        self.assertNotContains(home, reverse("admin:engine_post_changelist"))
        self.assertContains(home, reverse("admin:engine_source_changelist"))
        self.assertEqual(
            self.client.post(self.url, {"_continue": "1"}).status_code, 403
        )
        self.assertFalse(PostWorkingCopy.objects.exists())

    def test_shortcuts_and_search(self):
        home = self.client.get(reverse("admin:index"))
        for link in BeautifulSoup(home.content, "html.parser").select(
            ".desk-filters a"
        ):
            self.assertEqual(self.client.get(link["href"]).status_code, 200)
        for model in [Post, Source]:
            actions = admin.site.get_model_admin(model).get_actions(home.wsgi_request)
            self.assertNotIn("delete_selected", actions)
            self.assertIn("restore_selected", actions)
        for q in ["Rivera", "1981"]:
            payload = self.client.get(
                reverse("admin:engine_post_autocomplete_citations"), {"q": q}
            ).json()
            self.assertEqual(payload["results"][0]["key"], self.source.citation_key)
        for route in [
            "engine_post_add",
            "engine_page_add",
            "engine_source_add",
            "engine_asset_add",
        ]:
            self.assertEqual(
                self.client.get(reverse("admin:" + route)).status_code, 200
            )

    def test_recovery_is_private_and_resumes_without_touching_shared_copy(self):
        url = reverse("admin:engine_post_recovery")
        data = {
            **self.fields(),
            "_recovery_object": self.post.pk,
            "title": "Private",
            "_editorial_note": "Added context",
            "tags": [self.tag.pk],
            "content_markdown": "Interrupted",
        }
        result = self.client.post(url, data)
        token = result.json()["version"]
        saved = EditorRecovery.objects.get()
        self.assertNotIn("csrfmiddlewaretoken", saved.fields)
        self.assertNotIn("_desk_version", saved.fields)
        self.assertFalse(PostWorkingCopy.objects.exists())
        self.assertEqual(self.fields()["title"], "Article")
        self.assertEqual(self.client.post(url, data).status_code, 409)
        other = get_user_model().objects.create_superuser(username="other")
        self.client.force_login(other)
        self.assertNotContains(
            self.client.get(self.url, {"recover": token}), "Interrupted"
        )
        self.client.force_login(self.editor)
        resumed = self.fields(params={"recover": token})
        self.assertEqual(resumed["tags"], [str(self.tag.pk)])
        self.assertEqual(resumed["content_markdown"], "Interrupted")
        self.assertEqual(resumed["_editorial_note"], "Added context")
        self.assertEqual(
            self.client.post(self.url, {**resumed, "_continue": "1"}).status_code, 302
        )
        self.assertFalse(EditorRecovery.objects.exists())
        self.assertEqual(PostWorkingCopy.objects.get().fields["title"], ["Private"])
        self.post.refresh_from_db()
        self.assertEqual(self.post.title, "Article")

    def test_outdated_recovery_and_permissions(self):
        url = reverse("admin:engine_post_recovery")
        data = {
            **self.fields(),
            "_recovery_object": self.post.pk,
            "title": "Outdated",
            "content_markdown": "Retrieve this",
        }
        token = self.client.post(url, data).json()["version"]
        self.post.title = "New saved version"
        self.post.save()
        self.assertEqual(
            self.fields(params={"recover": token})["title"], "New saved version"
        )
        self.assertContains(self.client.get(self.url), "Retrieve this")
        data["_recovery_version"] = token
        self.assertEqual(self.client.post(url, data).status_code, 409)
        self.assertEqual(
            self.client.post(url, {**data, "_forget": "1"}).status_code, 200
        )
        self.assertFalse(EditorRecovery.objects.exists())
        self.client.force_login(
            get_user_model().objects.create_user(username="viewer", is_staff=True)
        )
        self.assertEqual(self.client.post(url, data).status_code, 403)
        self.assertEqual(self.client.get(url).status_code, 405)

    def test_recover_new_article_then_save(self):
        url = reverse("admin:engine_post_add")
        data = {
            **self.fields(url),
            "title": "New article",
            "content_markdown": "New text",
        }
        token = self.client.post(reverse("admin:engine_post_recovery"), data).json()[
            "version"
        ]
        self.assertFalse(Post.objects.filter(title="New article").exists())
        resumed = self.fields(url, {"recover": token})
        self.assertEqual(resumed["content_markdown"], "New text")
        response = self.client.post(url, {**resumed, "_save": "1"})
        self.assertEqual(response.status_code, 302)
        self.assertTrue(Post.objects.filter(title="New article").exists())
        self.assertFalse(EditorRecovery.objects.exists())

    def test_active_page_copy_and_apply(self):
        page = Page.objects.create(
            title="Current", slug="current", content="Live body", is_active=True
        )
        url = reverse("admin:engine_page_change", args=[page.pk])
        data = {
            **self.fields(url),
            "title": "Revised page",
            "content": "Revised text",
            "_continue": "1",
        }
        self.assertContains(self.client.get(url), "Save working copy")
        self.assertRedirects(self.client.post(url, data), url)
        page.refresh_from_db()
        self.assertEqual(page.content, "Live body")
        self.assertContains(
            self.client.get(reverse("admin:index")), "Page working copies"
        )
        self.assertContains(self.client.post(url, data), "Nothing was overwritten")
        copy = self.fields(url)
        self.assertEqual(copy["content"], "Revised text")
        self.assertEqual(
            self.client.post(url, {**copy, "_apply_post": "1"}).status_code, 302
        )
        page.refresh_from_db()
        self.assertEqual(page.title, "Revised page")
        self.assertIn(
            "Revised text", BeautifulSoup(page.content_html, "html.parser").text
        )
        self.assertFalse(PageWorkingCopy.objects.exists())

    def test_revision_note_and_arbitrary_baseline(self):
        first = self.post.revisions.get()
        for i in (2, 3):
            data = {
                **self.fields(),
                "content_markdown": f"Version {i}",
                "_editorial_note": f"Editor note {i}",
                "_apply_post": "1",
            }
            self.assertEqual(self.client.post(self.url, data).status_code, 302)
        latest = self.post.revisions.first()
        self.assertEqual(latest.editorial_note, "Editor note 3")
        url = reverse("admin:engine_post_revision_diff", args=[self.post.pk, latest.pk])
        response = self.client.get(url, {"compare": first.pk})
        self.assertEqual(response.context["prev_revision"], first)
        self.assertContains(response, "Editor note 3")
        other = Post.objects.create(
            title="Other", author=self.editor, content_markdown="Other text"
        )
        self.assertEqual(
            self.client.get(url, {"compare": other.revisions.get().pk}).status_code, 404
        )

    def test_reading_preview_is_transient(self):
        data = {
            **self.fields(),
            "editor_preview": "1",
            "object_id": self.post.pk,
            "title": "Fresh title",
            "abstract": "Draft *summary*",
            "tags": [self.tag.pk],
            "theme": "dark",
            "show_toc": "on",
            "content": f"# New section\n\nMath $x^2$ [@{self.source.citation_key}].",
        }
        response = self.client.post(reverse("admin:engine_post_preview_markdown"), data)
        html = BeautifulSoup(response.json()["html"], "html.parser")
        self.assertEqual(html.h1.get_text(strip=True), "Fresh title")
        self.assertEqual(html.html["data-theme"], "dark")
        self.assertIn("Archives", html.select_one("#page-metadata").text)
        self.assertTrue(html.select_one(".article-abstract em"))
        self.assertTrue(html.select_one('nav a[href="#new-section"]'))
        self.assertTrue(html.select_one("math msup"))
        self.assertTrue(html.select_one("#references"))
        self.assertFalse(html.find("script"))
        self.post.refresh_from_db()
        self.assertEqual(self.post.title, "Article")
        self.assertFalse(self.post.tags.exists())

    def test_studio_preserves_form_and_scopes_assets(self):
        for url in (
            self.url,
            reverse("admin:engine_post_add"),
            reverse("admin:engine_page_add"),
        ):
            classic = self.client.get(url, {"studio": "0"})
            self.assertNotContains(classic, 'id="studio-root"')
            studio = self.client.get(url)
            self.assertContains(studio, 'id="studio-root"')
            self.assertContains(studio, "admin-studio.js")
            self.assertContains(studio, "admin-studio.css")
            self.assertNotContains(studio, "data-md-helper-root")
            self.assertNotContains(
                studio, 'data-django-field="asset_markdown_reference_helper"'
            )
            self.assertEqual(
                set(self.fields(url)), set(self.fields(url, {"studio": "0"}))
            )
            self.assertNotContains(
                self.client.get(url, {"studio": "1", "_popup": "1"}), 'id="studio-root"'
            )

    def test_studio_save_preserves_tab_and_validates_inlines(self):
        url = self.url + "?studio=1&workspace=research"
        data = self.fields(url)
        data.update(
            {
                "content_markdown": "Edited body",
                "_continue": "1",
                "tags": [self.tag.pk],
                "further_reading-TOTAL_FORMS": "1",
                "further_reading-0-source": self.source.pk,
                "further_reading-0-position": "1",
                "further_reading-0-note": "Edited note",
            }
        )
        self.assertRedirects(self.client.post(url, data), url)
        self.post.refresh_from_db()
        self.assertEqual(self.post.content_markdown, "Live text")
        copy = self.fields(url)
        self.assertEqual(copy["content_markdown"], "Edited body")
        self.assertEqual(copy["further_reading-0-note"], "Edited note")
        self.assertEqual(copy["tags"], [str(self.tag.pk)])
        invalid = self.client.post(
            url, {**copy, "_apply_post": "1", "language": "x" * 127}
        )
        self.assertContains(invalid, "studio-root")
        self.assertTrue(invalid.context["adminform"].form.errors.get("language"))
        self.assertEqual(
            self.client.post(url, {**copy, "_apply_post": "1"}).status_code, 302
        )
        self.post.refresh_from_db()
        self.assertEqual(self.post.content_markdown, "Edited body")
        self.assertEqual(self.post.further_reading.get().note, "Edited note")

    def test_studio_does_not_grant_editing(self):
        reader = get_user_model().objects.create_user(
            username="observer", is_staff=True
        )
        reader.user_permissions.add(Permission.objects.get(codename="view_post"))
        self.client.force_login(reader)
        self.assertNotContains(
            self.client.get(self.url, {"studio": "1"}), "studio-root"
        )
        self.assertEqual(
            self.client.post(self.url + "?studio=1", {"_continue": "1"}).status_code,
            403,
        )

    def test_admin_cleanup_preview_protects_references_and_recent_trash(self):
        from datetime import timedelta

        from engine.models import Asset, AssetCollection, PageAsset, PostAsset

        items = [
            Asset(
                title=str(i),
                key=f"photo-{i}",
                asset_type="image",
                is_deleted=True,
                deleted_at=timezone.now() - timedelta(days=90),
            )
            for i in range(6)
        ]
        items[-1].deleted_at = timezone.now()
        Asset.all_objects.bulk_create(items)
        PostAsset.objects.create(post=self.post, asset=items[0])
        page = Page.objects.create(title="About", slug="about")
        PageAsset.objects.create(page=page, asset=items[1])
        collection = AssetCollection.objects.create(
            name="Maps", user=self.editor, cover_asset=items[2]
        )
        collection.assets.add(items[3])
        url = reverse("admin:engine_asset_cleanup")
        self.assertContains(self.client.get(url), "Preview changes")
        response = self.client.post(
            url, {"action": "preview", "cleanup_unused": "on", "days_old": "60"}
        )
        self.assertEqual(
            response.context["preview_results"]["unused_assets"]["count"], 1
        )
        self.assertContains(response, "photo-4")
        self.assertContains(response, 'value="60" selected')
        self.assertEqual(Asset.all_objects.count(), 6)
        self.assertEqual(
            self.client.post(url, {"action": "preview", "days_old": "-1"}).status_code,
            400,
        )

    def test_studio_shell_serves_all_sections(self):
        for route in (
            "index",
            "engine_post_changelist",
            "engine_asset_add",
            "engine_source_add",
            "engine_tag_add",
            "engine_sitesettings_changelist",
            "auth_group_add",
            "django_celery_beat_periodictask_add",
            "django_celery_results_taskresult_changelist",
        ):
            with self.subTest(route=route):
                response = self.client.get(reverse("admin:" + route), follow=True)
                self.assertContains(response, "admin-studio.js", count=1)
                self.assertContains(response, "admin-studio.css", count=1)
                self.assertContains(response, 'id="studio-navigation"', count=1)
        self.assertNotContains(
            self.client.get(reverse("admin:engine_source_add"), {"_popup": "1"}),
            'id="studio-navigation"',
        )
