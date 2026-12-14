"""Staff research workflow, including permissions, unwritten reviews and file routes."""

from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from engine.models import Post, PostCitation, PostFurtherReading, Source, SourceFile


class ResearchTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = get_user_model().objects.create_superuser(
            username="librarian", password="x"
        )
        cls.source = Source.objects.create(
            citation_key="garcia1995",
            title="Rainfall patterns",
            authors=[
                {"given": "Ana María", "family": "García"},
                {"literal": "Météo France"},
            ],
            issued_date={"date-parts": [[1995]]},
            doi="https://doi.org/10.1234/Alpha",
            isbn="978-0-262-03384-8",
            url="https://example.org/article",
            container_title="Hydrology",
            note="HiddenMemo",
        )
        cls.change = reverse("admin:engine_source_change", args=[cls.source.pk])
        cls.list_url = reverse("admin:engine_source_changelist")
        cls.search = reverse("admin:engine_post_autocomplete_citations")
        cls.create = reverse("admin:engine_post_create_source")

    def setUp(self):
        self.client.force_login(self.user)

    def submit(self, action, identifier, **more):
        return self.client.post(
            self.create,
            {"action": action, "identifier": identifier, **more},
            content_type="application/json",
        )

    def test_search_terms_both_entry_points(self):
        for term in (
            "A. Garcia",
            "Meteo France",
            "Hydrology",
            "García 1995",
            "[@garcia1995, p. 24]",
            "https://example.org/article",
            "doi:10.1234/alpha",
            "ISBN-13: 9780262033848",
        ):
            with self.subTest(term=term):
                results = self.client.get(self.search, {"q": term}).json()["results"]
                self.assertEqual([r["key"] for r in results], ["garcia1995"])
                self.assertEqual(results[0]["venue"], "Hydrology")
                self.assertContains(
                    self.client.get(self.list_url, {"q": term}), self.change
                )
        self.assertEqual(
            self.client.get(self.search, {"q": "HiddenMemo"}).json()["results"], []
        )

    def test_key_priority_and_trash(self):
        Source.objects.create(citation_key="aaa", title="Read garcia1995")
        Source.objects.create(citation_key="aa", title="garcia1995", is_deleted=True)
        result = self.client.get(self.search, {"q": "garcia1995"}).json()["results"]
        self.assertEqual([r["key"] for r in result], ["garcia1995", "aaa"])
        self.assertEqual(
            self.submit("review", "@garcia1995").json()["key"], "garcia1995"
        )

    def test_staff_can_cite_without_source_edit_link(self):
        staff = get_user_model().objects.create_user(username="staff", is_staff=True)
        self.client.force_login(staff)
        self.assertEqual(self.client.get(self.search).json()["results"][0]["edit"], "")
        self.assertEqual(self.submit("review", "A precise title").status_code, 200)
        self.client.logout()
        self.assertEqual(self.client.get(self.search).status_code, 302)

    @patch("engine.bibliography.metadata_resolvers.resolve_doi")
    def test_reuse_normalized_identifiers(self, resolve):
        for text in ("doi:10.1234/ALPHA", "ISBN: 9780262033848"):
            self.assertTrue(self.submit("review", text).json()["existing"])
        resolve.assert_not_called()

    @patch("engine.bibliography.metadata_resolvers.resolve_doi")
    def test_signed_review_has_no_writes_until_confirmed(self, resolve):
        resolve.return_value = {
            "type": "book",
            "title": "New book",
            "author": [{"literal": "Research team"}],
            "issued": {"date-parts": [[2010]]},
            "note": "not returned",
        }
        identifier = "10.4567/article"
        proposal = self.submit("review", identifier).json()
        self.assertNotIn("note", proposal["fields"])
        self.assertEqual(Source.objects.count(), 1)
        self.assertEqual(
            self.submit("confirm", identifier, ticket="bad").status_code, 400
        )
        self.assertEqual(
            self.submit("confirm", "different", ticket=proposal["ticket"]).status_code,
            400,
        )
        self.assertEqual(
            self.submit("confirm", identifier, ticket=proposal["ticket"]).status_code,
            201,
        )
        self.assertTrue(
            self.submit("confirm", identifier, ticket=proposal["ticket"]).json()[
                "existing"
            ]
        )
        resolve.assert_called_once_with(identifier)
        book = Source.objects.get(doi=identifier)
        self.assertEqual(book.source_type, "book")
        self.assertEqual(book.year, "2010")

    @patch("engine.bibliography.metadata_resolvers.resolve_url")
    def test_lookup_is_read_only(self, resolve):
        resolve.return_value = {"title": "Proposed title", "publisher": "Library"}
        result = self.submit("lookup", self.source.url, field="url").json()
        self.assertEqual(result["fields"]["title"], "Proposed title")
        self.assertEqual(result["match"]["key"], self.source.citation_key)
        self.source.refresh_from_db()
        self.assertEqual(self.source.title, "Rainfall patterns")
        self.assertEqual(self.source.publisher, "")
        self.assertNotContains(self.client.get(self.change), 'name="_fetch_url"')
        self.assertNotContains(self.client.get(self.change), 'name="citation_key"')
        resolve.return_value = None
        self.assertEqual(
            self.submit("lookup", self.source.url, field="url").status_code, 502
        )

    def test_form_review_and_stable_key(self):
        data = {
            "title": "Another chapter",
            "url_status": "unchecked",
            "source_type": "chapter",
            "isbn": "ISBN: 9780262033848",
            "files-TOTAL_FORMS": "0",
            "files-INITIAL_FORMS": "0",
        }
        url = reverse("admin:engine_source_add")
        self.assertContains(self.client.post(url, data), "Already in Sources")
        data["distinct_work"] = "on"
        self.assertEqual(self.client.post(url, data).status_code, 302)
        chapter = Source.objects.get(title="Another chapter")
        self.assertEqual(chapter.isbn, "9780262033848")
        data["citation_key"] = "changedkey"
        data["title"] = "Revised chapter"
        response = self.client.post(
            reverse("admin:engine_source_change", args=[chapter.pk]), data
        )
        self.assertEqual(response.status_code, 302)
        chapter.refresh_from_db()
        self.assertEqual(chapter.title, "Revised chapter")
        self.assertNotEqual(chapter.citation_key, "changedkey")

    def test_reference(self):
        response = self.client.get(
            reverse("admin:engine_reference_preview"),
            {"key": self.source.citation_key, "style": "mla"},
        )
        self.assertEqual(response.json()["style"], "modern-language-association")
        self.assertIn("rainfall", response.json()["reference"].lower())
        self.assertNotContains(response, "HiddenMemo")

    def test_updated_url_is_due_now(self):
        source = self.source
        Source.objects.filter(pk=source.pk).update(
            url_last_checked=timezone.now(), url_check_count=2
        )
        source.refresh_from_db()
        source.url = "https://example.org/new"
        source.save(update_fields=["url"])
        source.refresh_from_db()
        self.assertIsNone(source.url_last_checked)
        self.assertEqual(source.url_check_count, 0)
        self.assertContains(
            self.client.get(self.list_url, {"review": "due"}), self.change
        )

    def test_access_follows_live_citation(self):
        file = SourceFile(
            source=self.source,
            file="research/hidden-location/file.pdf",
            original_filename="Example.pdf",
            kind="pdf",
            is_public=True,
            sha256="a" * 64,
        )
        SourceFile.objects.bulk_create([file])
        response = self.client.get(self.change)
        self.assertContains(response, "waiting for live citation")
        self.assertContains(response, "Preview PDF")
        self.assertContains(response, file.get_absolute_url() + "?download=1")
        self.assertNotContains(response, "hidden-location")
        self.assertContains(
            self.client.get(self.list_url, {"review": "waiting"}), self.change
        )
        post = Post.objects.create(
            title="First",
            slug="first",
            status="published",
            visibility="public",
            published_at=timezone.now(),
            author=self.user,
        )
        PostFurtherReading.objects.create(source=self.source, post=post, position=0)
        self.assertContains(self.client.get(self.change), "waiting for live citation")
        PostCitation.objects.create(source=self.source, post=post, position=0)
        response = self.client.get(self.change)
        self.assertContains(response, "Public via live citation")
        self.assertContains(response, "Further reading")
        self.assertNotContains(
            self.client.get(self.list_url, {"review": "waiting"}), self.change
        )
        staff = get_user_model().objects.create_user(username="observer", is_staff=True)
        staff.user_permissions.add(
            *Permission.objects.filter(codename__in=["view_source", "view_sourcefile"])
        )
        self.client.force_login(staff)
        response = self.client.get(self.change)
        self.assertContains(response, "Preview PDF")
        self.assertNotContains(response, "hidden-location")
        self.assertNotContains(response, 'id="research-tools"')
