"""Exercise the worker pool and a separate SQL connection on a test-only queue."""

import time
from uuid import uuid4

from celery.contrib.testing.worker import start_worker
from django.contrib.auth import get_user_model
from django.test import TransactionTestCase

from ATProject.celery import app
from engine.models import Post, Source
from engine.render_queue import request_render
from engine.tasks import update_post_derived_content


class RenderWorkerTests(TransactionTestCase):
    def test_worker_sees_committed_correction(self):
        author = get_user_model().objects.create(username="reviewer")
        source = Source.objects.create(title="First edition", citation_key="proof")
        post = Post.objects.create(
            author=author,
            title="Check the record",
            content_markdown="See [@proof, p. 7].",
            status="published",
        )
        Source.objects.filter(pk=source.pk).update(title="Second edition")
        request_render(post.pk, enqueue=False)
        queue = f"test-renders-{uuid4().hex}"
        # send_task bypasses eager execution. No production broker or queue.
        with self.assertWarnsRegex(Warning, "task_always_eager"):
            app.send_task(
                update_post_derived_content.name,
                args=[post.pk],
                queue=queue,
                ignore_result=True,
            )
        with start_worker(
            app, queues=[queue], perform_ping_check=False, pool="solo", loglevel="ERROR"
        ):
            deadline = time.monotonic() + 12
            while time.monotonic() < deadline:
                post.refresh_from_db()
                if not post.render_pending:
                    break
                time.sleep(0.1)
        self.assertFalse(post.render_pending)
        self.assertIn("Second edition", post.content_html_cached)
        self.assertTrue(
            post.editions.filter(generation=post.render_generation).exists()
        )
