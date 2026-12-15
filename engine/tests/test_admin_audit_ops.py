"""Regression checks for the operations, lists and organization audit."""

from datetime import timedelta
from unittest.mock import patch

from django.contrib import admin
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.cache import cache
from django.core.exceptions import PermissionDenied
from django.test import RequestFactory, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from django_celery_beat.models import IntervalSchedule, PeriodicTask
from django_celery_results.models import TaskResult

from engine.admin.celery_status import active_tasks_for_asset
from engine.admin.operations import queue_params
from engine.models import (
    Asset,
    Category,
    Post,
    RenderFailure,
    SavedQueue,
    Source,
    SourceFile,
    Tag,
    TagAlias,
)
from engine.tasks import (
    recover_pending_renders,
    render_marker,
    update_post_derived_content,
)


class StudioOperationsTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.operator = get_user_model().objects.create_superuser(username="operator")
        cls.staff = get_user_model().objects.create_user(
            username="staff", is_staff=True
        )
        cls.task = PeriodicTask.objects.create(
            name="Sample",
            task="engine.tasks.slow_add",
            interval=IntervalSchedule.objects.create(every=2, period="hours"),
        )
        cls.post = Post.objects.create(
            author=cls.operator, title="Atlas", content_markdown="Open"
        )
        cls.asset = Asset.objects.create(title="Map", key="map", asset_type="image")
        cls.source = Source.objects.create(title="Atlas", citation_key="atlas")

    def setUp(self):
        self.client.force_login(self.operator)
        self.request = RequestFactory().get("/")
        self.request.user = self.operator

    def grant(self, *permissions):
        self.staff.user_permissions.add(
            *Permission.objects.filter(codename__in=permissions)
        )
        self.request.user = get_user_model().objects.get(pk=self.staff.pk)
        self.client.force_login(self.request.user)

    def test_schedules_and_results_are_read_only(self):
        for model in (PeriodicTask, IntervalSchedule, TaskResult):
            ma = admin.site.get_model_admin(model)
            self.assertFalse(ma.has_change_permission(self.request))
            self.assertFalse(ma.has_add_permission(self.request))
            self.assertFalse(ma.has_delete_permission(self.request))
            self.assertFalse(ma.get_actions(self.request))
        for model in (PeriodicTask, IntervalSchedule):
            obj = model.objects.first()
            self.assertEqual(
                self.client.get(
                    reverse(
                        "admin:"
                        + model._meta.label_lower.replace(".", "_")
                        + "_change",
                        args=[obj.pk],
                    )
                ).status_code,
                200,
            )
        with self.settings(CELERY_RESULT_BACKEND="rediss://user:secret@example.com"):
            response = self.client.get(
                reverse("admin:django_celery_results_taskresult_changelist")
            )
            self.assertContains(response, "Redis results")
            self.assertNotContains(response, "secret@")
            self.assertContains(response, reverse("admin:celery_status"), count=1)
            self.assertNotContains(response, "Add task result")

    @override_settings(
        CELERY_BEAT_SCHEDULER="django_celery_beat.schedulers:DatabaseScheduler"
    )
    @patch("django_celery_beat.admin.PeriodicTaskAdmin.run_tasks")
    def test_active_scheduler_roles_and_confirmation(self, run):
        path = reverse("admin:django_celery_beat_periodictask_changelist")
        ma = admin.site.get_model_admin(PeriodicTask)
        self.grant("view_periodictask")
        for action in ("enable_tasks", "disable_tasks", "toggle_tasks", "run_tasks"):
            self.assertNotIn(action, ma.get_actions(self.request))
            with self.assertRaises(PermissionDenied):
                getattr(ma, action)(self.request, PeriodicTask.objects.all())
        self.grant("change_periodictask")
        self.assertIn("disable_tasks", ma.get_actions(self.request))
        self.assertNotIn("run_tasks", ma.get_actions(self.request))
        self.client.force_login(self.operator)
        data = {"action": "run_tasks", "_selected_action": [self.task.pk]}
        response = self.client.post(path, data)
        self.assertContains(response, "Run 1 now")
        run.assert_not_called()
        self.client.post(path, {**data, "confirm_run": response.context["token"]})
        run.assert_called_once()

    @patch("engine.admin.celery_status._cached_inspect")
    def test_diagnostics_guard_and_redaction(self, inspect):
        url = reverse("admin:celery_status")
        self.grant("view_post")
        self.assertEqual(self.client.get(url, {"refresh": 1}).status_code, 403)
        self.assertNotContains(self.client.get(reverse("admin:index")), url)
        inspect.assert_not_called()
        self.grant("view_taskresult")
        self.assertEqual(self.client.get(url).status_code, 403)
        self.assertNotContains(
            self.client.get(
                reverse("admin:django_celery_results_taskresult_changelist")
            ),
            url,
        )
        self.grant("view_operations")
        inspect.side_effect = lambda method: (
            {"worker": [{"name": "example.job", "args": ["secret-text"]}]}
            if method == "active"
            else {}
        )
        response = self.client.get(url)
        self.assertContains(response, "job")
        self.assertNotContains(response, "secret-text")
        self.assertContains(response, "Reservations unknown")
        self.assertContains(response, "Broker backlog is not measured")
        self.assertContains(self.client.get(reverse("admin:index")), url)

    @patch("engine.admin.celery_status._cached_inspect")
    def test_active_assets(self, inspect):
        inspect.return_value = {
            "worker": [
                {"name": "engine.tasks.update_post_derived_content", "args": [12]},
                {"name": "engine.tasks.bulk_generate_renditions", "args": "[[3, 123]]"},
                {
                    "name": "engine.tasks.generate_renditions_async",
                    "args": "(12, [400])",
                },
                {
                    "name": "engine.tasks.bulk_extract_metadata",
                    "kwargs": {"asset_ids": [12, 13]},
                },
            ]
        }
        rows = active_tasks_for_asset(Asset(pk=12))
        self.assertEqual(
            [r["task_short_name"] for r in rows],
            ["generate_renditions_async", "bulk_extract_metadata"],
        )

    def test_tag_counts_and_light_tag_label(self):
        tag = Tag.objects.create(
            name="Snow", color="#FFFFFF", parent=Tag.objects.create(name="Places")
        )
        for alias in ("Ice", "Frost"):
            TagAlias.objects.create(tag=tag, alias=alias)
        self.post.tags.add(tag)
        draft = Post.objects.create(title="Second", author=self.operator)
        draft.tags.add(tag)
        Post.all_objects.filter(pk=draft.pk).update(is_deleted=True)
        Tag.objects.filter(pk=tag.pk).update(usage_count=17)
        url = reverse("admin:engine_tag_changelist")
        self.client.post(
            url, {"action": "update_usage_counts", "_selected_action": [tag.pk]}
        )
        tag.refresh_from_db()
        self.assertEqual(tag.usage_count, 1)
        self.assertNotContains(self.client.get(url), "color:#fff;font-weight")

    def test_merge_permissions(self):
        self.grant("change_source", "change_category", "change_tag")
        for model, action in [
            (Tag, "merge_topics"),
            (Category, "merge_topics"),
            (Source, "merge_sources"),
        ]:
            ma = admin.site.get_model_admin(model)
            self.assertNotIn(action, ma.get_actions(self.request))
            with self.assertRaises(PermissionDenied):
                getattr(ma, action)(self.request, model.objects.all())
        self.grant("delete_source")
        SourceFile.objects.bulk_create(
            [SourceFile(source=self.source, file="research/atlas.pdf")]
        )
        other = Source.objects.create(title="Other", citation_key="other")
        response = self.client.post(
            reverse("admin:engine_source_changelist"),
            {"action": "merge_sources", "_selected_action": [self.source.pk, other.pk]},
            follow=True,
        )
        self.assertContains(response, "change access to research files")
        self.assertEqual(Source.objects.count(), 2)

    def test_trash_with_filters(self):
        for item, key, mode in [
            (self.post, "editorial", "mine"),
            (self.asset, "quality", "alt"),
            (self.source, "review", "details"),
        ]:
            type(item).all_objects.filter(pk=item.pk).update(is_deleted=True)
            url = reverse(f"admin:engine_{item._meta.model_name}_changelist")
            self.assertEqual(
                self.client.get(url, {key: mode, "is_deleted__exact": 1})
                .context["cl"]
                .result_count,
                1,
            )
            self.assertEqual(
                self.client.get(url, {key: mode}).context["cl"].result_count, 0
            )

    def test_saved_queue_identity_and_sort(self):
        url = reverse("admin:desk_queues")
        self.client.post(
            url, {"model": "source", "name": "Review", "query": "o=-1&review=broken"}
        )
        row = SavedQueue.objects.get()
        self.assertIn("_queue_sort=-work_title", row.query)
        ma = admin.site.get_model_admin(Source)
        with patch.object(ma, "list_display", tuple(reversed(ma.list_display))):
            self.assertIn("o=-7", queue_params(self.request, ma, row.query)[0])
        self.client.post(
            url, {"model": "post", "name": "Review", "query": "q=overwritten"}
        )
        row.refresh_from_db()
        self.assertEqual(row.model, "source")
        self.assertEqual(
            queue_params(self.request, ma, "o=3&obsolete=1&q=atlas")[0], "q=atlas"
        )

    def test_render_states_and_recovery(self):
        posts = Post.objects.bulk_create(
            [
                Post(
                    title=f"Map {i}",
                    slug=f"map-{i}",
                    author=self.operator,
                    render_pending=True,
                )
                for i in range(110)
            ]
        )
        RenderFailure.objects.bulk_create(
            [
                RenderFailure(post=p, generation=p.render_generation, reason="Example")
                for p in posts
            ]
        )
        RenderFailure.objects.update(failed_at=timezone.now() - timedelta(days=1))
        Post.objects.filter(pk=self.post.pk).update(render_pending=True)
        self.post.refresh_from_db()
        with patch("engine.render_queue.dispatch") as send:
            recover_pending_renders.run()
            self.assertEqual(send.call_count, 21)
            send.assert_any_call(self.post.pk)
        key = render_marker(self.post.pk, self.post.render_generation)
        cache.set(key, True)
        self.addCleanup(cache.delete, key)
        response = self.client.get(reverse("admin:index"))
        self.assertContains(response, "Render failed")
        self.assertContains(response, "Rendering <b>1</b>")
        self.assertContains(response, "Awaiting render <b>0</b>")
        for mode, count in [("running", 1), ("waiting", 0), ("failed", 110)]:
            self.assertEqual(
                self.client.get(
                    reverse("admin:engine_post_changelist"), {"editorial": mode}
                )
                .context["cl"]
                .result_count,
                count,
            )
        cache.delete(key)
        self.assertContains(
            self.client.get(reverse("admin:index")), "Awaiting render <b>1</b>"
        )

    def test_failed_manual_retry_preserves_cooldown(self):
        self.post.refresh_from_db()
        failure = RenderFailure.objects.create(
            post=self.post,
            generation=self.post.render_generation,
            reason="Error",
            retry_at=timezone.now(),
        )
        previous = failure.retry_at
        with (
            patch("engine.markdown.renderer.render_markdown", side_effect=ValueError),
            self.assertRaises(Exception),
        ):
            update_post_derived_content.run(self.post.pk)
        failure.refresh_from_db()
        self.assertEqual(failure.retry_at, previous)

    def test_media_history_and_recovery_privacy(self):
        from engine.admin.media_cleanup import protected_references
        from engine.models import (
            EditorRecovery,
            PostRevision,
            PostWorkingCopy,
            PublishedEdition,
        )
        from engine.models.post import DiscardedCopy

        fields = {"post_assets-0-asset": [str(self.asset.pk)]}
        DiscardedCopy.objects.create(post=self.post, fields=fields)
        self.assertIn(str(self.asset.pk), protected_references()[2])
        PostWorkingCopy.objects.create(post=self.post, fields=fields)
        EditorRecovery.objects.create(
            editor=self.staff, kind="post", post=self.post, fields=fields
        )
        PublishedEdition.objects.create(
            post=self.post,
            generation=1,
            snapshot={"figures": [{"asset__id": self.asset.pk}]},
        )
        PostRevision.objects.create(
            post=self.post, version=44, content_markdown="![Map](@asset:map)"
        )
        url = reverse("admin:engine_asset_changelist")
        data = {"action": "usage_report", "_selected_action": [self.asset.pk]}
        response = self.client.post(url, data)
        for label in [
            "Published edition",
            "Revision",
            "Recoverable discard",
            "Working copy",
        ]:
            self.assertContains(response, label)
        self.assertNotContains(response, "Your recovery")
        EditorRecovery.objects.create(
            editor=self.operator, kind="post", post=self.post, fields=fields
        )
        self.assertContains(self.client.post(url, data), "Your recovery")

    def test_source_duplicates_scoped_to_location(self):
        other = Source.objects.create(title=self.source.title, citation_key="other")
        url = reverse("admin:engine_source_changelist")
        filters = {"review": "duplicates"}
        self.assertEqual(self.client.get(url, filters).context["cl"].result_count, 2)
        Source.all_objects.filter(pk=other.pk).update(is_deleted=True)
        self.assertEqual(self.client.get(url, filters).context["cl"].result_count, 0)
        Source.all_objects.filter(pk=self.source.pk).update(is_deleted=True)
        self.assertEqual(
            self.client.get(url, {**filters, "is_deleted__exact": "1"})
            .context["cl"]
            .result_count,
            2,
        )
