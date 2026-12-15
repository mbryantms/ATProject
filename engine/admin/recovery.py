"""Private autosaves are independent of the shared editorial working copy."""

import json

from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.http import Http404, JsonResponse
from django.urls import path, reverse
from django.utils.decorators import method_decorator
from django.views.decorators.http import require_POST

from engine.models import EditorRecovery


class RecoveryMixin:
    @property
    def recovery_url_name(self):
        return f"engine_{self.opts.model_name}_recovery"

    def get_urls(self):
        return [
            path(
                "recovery/",
                self.admin_site.admin_view(self.recovery_view),
                name=self.recovery_url_name,
            )
        ] + super().get_urls()

    def recoveries(self, request, obj):
        return EditorRecovery.objects.filter(
            editor=request.user,
            kind=self.opts.model_name,
            **{self.opts.model_name: obj},
        )

    def clear_recovery(self, request, obj):
        token = request.POST.get("_recovery_version")
        if token:
            snapshot = self.recoveries(request, obj).select_for_update().first()
            if snapshot and token == snapshot.updated_at.isoformat():
                snapshot.delete()

    def recovery_context(self, request, obj, version):
        from .working_copy import form_data

        context = {
            "recovery_url": reverse("admin:" + self.recovery_url_name),
            "recovery_version": request.POST.get("_recovery_version", ""),
        }
        if request.method == "GET":
            snapshot = self.recoveries(request, obj).first()
            if snapshot:
                token = snapshot.updated_at.isoformat()
                if request.GET.get("recover") == token and snapshot.base == version:
                    request.desk_values = form_data(snapshot)
                    context.update(recovery_version=token, resumed=True)
                else:
                    context.update(snapshot=snapshot, snapshot_token=token)
                    if snapshot.base != version:
                        context["outdated"] = True
                        context["old_fields"] = json.dumps(
                            snapshot.fields, ensure_ascii=False, indent=2
                        )
                        context["old_body"] = form_data(snapshot).get(
                            self.body_field, ""
                        )
        data = (
            request.POST
            if request.method == "POST"
            else getattr(request, "desk_values", {})
        )
        context["editorial_note"] = data.get("_editorial_note", "")
        return context

    def add_view(self, request, form_url="", extra_context=None):
        context = {**(extra_context or {}), **self.recovery_context(request, None, "")}
        return super().add_view(request, form_url, context)

    def response_add(self, request, obj, **kwargs):
        self.clear_recovery(request, None)
        return super().response_add(request, obj, **kwargs)

    @method_decorator(require_POST)
    @transaction.atomic
    def recovery_view(self, request):
        from .working_copy import edit_version

        object_id = request.POST.get("_recovery_object")
        obj = None
        version = ""
        if object_id:
            obj = self.get_object(request, object_id)
            if obj is None:
                raise Http404
            obj = self.model._base_manager.select_for_update().get(pk=obj.pk)
            if not self.has_change_permission(request, obj):
                raise PermissionDenied
            version = edit_version(obj, self.copies(obj).first())
        elif not self.has_add_permission(request):
            raise PermissionDenied
        else:
            # Serialize simultaneous first autosaves on two new-item tabs.
            request.user._meta.model.objects.select_for_update().get(pk=request.user.pk)

        snapshot = self.recoveries(request, obj).select_for_update().first()
        token = snapshot.updated_at.isoformat() if snapshot else ""
        if request.POST.get("_recovery_version", "") != token:
            return JsonResponse(
                {"error": "Recovery changed in another tab."}, status=409
            )
        if "_forget" in request.POST:
            if snapshot:
                snapshot.delete()
            return JsonResponse({"version": ""})
        if request.POST.get("_desk_version", "") != version or (
            snapshot and snapshot.base != version
        ):
            return JsonResponse({"error": "Saved version changed."}, status=409)
        if self.body_field not in request.POST or "title" not in request.POST:
            return JsonResponse({"error": "Incomplete form."}, status=400)
        if snapshot is None:
            snapshot = EditorRecovery(
                editor=request.user,
                kind=self.opts.model_name,
                base=version,
                **{self.opts.model_name: obj},
            )
        snapshot.fields = self.editor_values(request, obj)
        snapshot.save()
        return JsonResponse({"version": snapshot.updated_at.isoformat()})
