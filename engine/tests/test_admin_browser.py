"""Opt-in real Django admin browser regression. No existing staff session required."""

import os
import subprocess
from unittest import skipUnless

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone

from engine.admin.working_copy import live_version
from engine.models import (
    Asset,
    AssetMetadata,
    AssetRendition,
    AssetTag,
    Page,
    PageWorkingCopy,
    Post,
    PostCitation,
    PostSimilarity,
    PostWorkingCopy,
    Source,
)


@skipUnless(
    os.environ.get("ADMIN_BROWSER_CHECKS") == "1",
    "Run after building Studio and installing Chromium",
)
@override_settings(
    MEDIA_URL="/media/",
    SESSION_COOKIE_SECURE=False,
    CSRF_COOKIE_SECURE=False,
    SECURE_SSL_REDIRECT=False,
    INTERNAL_IPS=[],
    SESSION_ENGINE="django.contrib.sessions.backends.db",
)
class AdminBrowserTests(StaticLiveServerTestCase):
    host = "127.0.0.1"

    def test_editor(self):
        user = get_user_model().objects.create_superuser(
            username="browser-editor", password=None
        )
        post = Post.objects.create(
            title="Review the river",
            author=user,
            slug="river-study",
            content_markdown="## Field notes\n\nRiver records",
            status="published",
            published_at=timezone.now(),
        )
        PostWorkingCopy.objects.create(
            post=post,
            editor=user,
            base=live_version(post),
            fields={"content_markdown": [post.content_markdown + " draft"]},
        )
        page = Page.objects.create(
            title="About", slug="about", content="Current edition", is_active=True
        )
        PageWorkingCopy.objects.create(
            page=page,
            editor=user,
            base=live_version(page),
            fields={
                "title": ["About draft"],
                "content": ["Draft content"],
                "slug": ["about"],
                "is_active": ["on"],
            },
        )
        source = Source.objects.create(
            citation_key="survey2025",
            title="Survey of the river",
            authors=[{"family": "Rivera"}],
            issued_date={"date-parts": [[2025]]},
        )
        PostCitation.objects.create(post=post, source=source, position=1)
        related = Post.objects.create(
            author=user,
            title="Related study of historical river crossings and transportation routes",
            slug="related-river",
        )
        PostSimilarity.objects.create(
            source_post=post,
            target_post=related,
            score=1.0272,
            components={
                "content": 0.1234,
                "series": 1.0,
                "backlink": 0.4,
                "citation": 0.0,
                "category": 1.0,
                "recency": 0.54,
            },
        )
        asset = Asset.objects.bulk_create(
            [
                Asset(
                    title="Waterfront map",
                    key="img-waterfront-map",
                    asset_type="image",
                    file="assets/large.png",
                    status="ready",
                    width=3200,
                    height=2400,
                )
            ]
        )[0]
        AssetMetadata.objects.create(
            asset=asset, camera_model="Model A", average_color="#c0b090"
        )
        AssetRendition.objects.bulk_create(
            [
                AssetRendition(
                    asset=asset,
                    file=f"assets/{width}.webp",
                    format="webp",
                    width=width,
                    height=width * 3 // 4,
                    file_size=width * 100,
                    status="completed",
                )
                for width in (400, 2400)
            ]
        )
        asset.asset_tags.add(AssetTag.objects.create(name="Archives"))
        AssetTag.objects.create(name="Illustrations")
        self.client.force_login(user)
        try:
            subprocess.run(
                ["node", "browser/admin.cjs"],
                check=True,
                cwd=settings.BASE_DIR,
                timeout=240,
                env={
                    **os.environ,
                    "ADMIN_TEST_URL": self.live_server_url
                    + reverse("admin:engine_post_change", args=[post.pk]),
                    "ADMIN_TEST_ASSET": reverse(
                        "admin:engine_asset_change", args=[asset.pk]
                    ),
                    "ADMIN_TEST_PAGE": reverse(
                        "admin:engine_page_change", args=[page.pk]
                    ),
                    "ADMIN_TEST_SESSION": self.client.cookies[
                        settings.SESSION_COOKIE_NAME
                    ].value,
                },
            )
            post.refresh_from_db()
            page.refresh_from_db()
            self.assertEqual(post.title, "Review the river")
            self.assertEqual(page.content, "Current edition")
            self.assertTrue(PostWorkingCopy.objects.filter(post=post).exists())
            self.assertTrue(PageWorkingCopy.objects.filter(page=page).exists())
        finally:
            self.client.logout()
