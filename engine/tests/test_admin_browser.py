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

from engine.models import Post, Source


@skipUnless(
    os.environ.get("ADMIN_BROWSER_CHECKS") == "1",
    "Run after building Studio and installing Chromium",
)
@override_settings(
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
        Source.objects.create(
            citation_key="survey2025",
            title="Survey of the river",
            authors=[{"family": "Rivera"}],
            issued_date={"date-parts": [[2025]]},
        )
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
                    "ADMIN_TEST_SESSION": self.client.cookies[
                        settings.SESSION_COOKIE_NAME
                    ].value,
                },
            )
        finally:
            self.client.logout()
