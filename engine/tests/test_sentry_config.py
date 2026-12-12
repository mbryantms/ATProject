"""The Sentry options in settings must be accepted by the installed SDK.

``sentry_sdk.init`` raises ``TypeError`` on an option it does not know, and it
runs while settings are imported, so a stale option name takes the whole app
down the moment ``SENTRY_DSN`` is set. That only shows up in production (tests
and local dev run without a DSN), which is how the sentry-sdk 2 -> 3 rename of
``profiles_sample_rate`` / ``send_default_pii`` would have slipped through.
"""

import sentry_sdk
from django.conf import settings
from django.test import SimpleTestCase


class SentryInitOptionsTests(SimpleTestCase):
    def _client(self):
        # No DSN: the client validates options but never opens a transport.
        return sentry_sdk.Client(dsn=None, **settings.SENTRY_INIT_OPTIONS)

    def test_installed_sdk_accepts_every_option(self):
        client = self._client()
        for key in settings.SENTRY_INIT_OPTIONS:
            self.assertIn(key, client.options)

    def test_personal_data_collection_stays_off(self):
        collected = self._client().options["data_collection"]
        self.assertFalse(collected["user_info"])
        self.assertEqual(collected["cookies"]["mode"], "off")
        self.assertEqual(collected["http_bodies"], [])
