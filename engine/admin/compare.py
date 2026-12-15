"""Compare earlier editor forms without saving, publishing, or replaying old row IDs."""

from copy import copy

from django import forms
from django.contrib import messages
from django.core import signing
from django.core.exceptions import BadRequest
from django.http import QueryDict
from django.shortcuts import render
from django.utils.text import capfirst


def _initial(form):
    """Serialize the unbound editor in the same format as a working copy."""
    values = {}
    for name, field in form.fields.items():
        if field.disabled:
            continue
        value = form[name].value()
        widget = field.widget
        if isinstance(widget, forms.CheckboxInput):
            if value:
                values[name] = ["on"]
        elif isinstance(widget, forms.MultiWidget):
            parts = widget.decompress(value)
            for suffix, part, control in zip(
                widget.widgets_names, parts, widget.widgets, strict=True
            ):
                values[name + suffix] = [str(control.format_value(part) or "")]
        elif isinstance(field, forms.ModelMultipleChoiceField):
            if value:
                values[name] = [str(pk) for pk in value]
        else:
            formatted = widget.format_value(value)
            if isinstance(formatted, (list, tuple)):
                formatted = formatted[0] if formatted else ""
            values[name] = [str(formatted if formatted is not None else "")]
    return values


def _label(field, values):
    if isinstance(field, forms.BooleanField):
        return "Yes" if values and values[0] not in ("", "False", "false") else "No"
    if isinstance(field, forms.ModelChoiceField) and values:
        try:
            labels = {
                str(v.pk): str(field.label_from_instance(v))
                for v in field.queryset.filter(pk__in=[i for i in values if i])
            }
        except ValueError, TypeError, forms.ValidationError:
            labels = {}
        return ", ".join(labels.get(v, f"Unavailable (ID {v})") for v in values if v)
    if isinstance(field, forms.ChoiceField):
        choices = {str(k): str(v) for k, v in field.choices}
        return ", ".join(choices.get(v, v) for v in values if v)
    return "\n".join(values).replace("\r\n", "\n")


def _rows(data, prefix):
    """Index existing rows by database identity, and additions by their related object."""
    result = {}
    for key, values in data.items():
        if not key.startswith(prefix + "-"):
            continue
        index, _, field = key[len(prefix) + 1 :].partition("-")
        if index.isdecimal() and len(index) < 6:
            result.setdefault(int(index), {})[field] = values
    return result


def _first(row, name):
    return (row.get(name) or [""])[0]


def _related(formset):
    return next(
        (
            key
            for key, field in formset.form.base_fields.items()
            if isinstance(field, forms.ModelChoiceField)
        ),
        None,
    )


def _inline_diffs(formset, inline, base, older, selected, changes):
    """Recover a related row as one unit. Never copy old management or owner fields."""
    prefix = formset.prefix
    if prefix + "-TOTAL_FORMS" not in older:
        return
    fields = formset.form.base_fields
    related = _related(formset)
    pk = formset.model._meta.pk.name
    current = _rows(base, prefix)
    initial = {str(form.instance.pk): form for form in formset.initial_forms}

    def identity(row):
        if _first(row, pk):
            return "id:" + _first(row, pk)
        if related and _first(row, related):
            return "new:" + _first(row, related)
        return None

    def describe(row):
        if not row:
            return "No entry"
        if _first(row, "DELETE"):
            return "Remove this entry"
        return "\n".join(
            f"{capfirst(field.label or name)} · {display}"
            for name, field in fields.items()
            if name != formset.fk.name and (display := _label(field, row.get(name, [])))
        )

    positions = {identity(row): i for i, row in current.items() if identity(row)}
    for index, row in _rows(older, prefix).items():
        key = identity(row)
        if not key:
            continue
        pos = positions.get(key)
        existing = current.get(pos, {})
        rid = _first(row, pk)
        if not rid and _first(row, "DELETE"):
            continue
        if existing and all(existing.get(k) == row.get(k) for k in [*fields, "DELETE"]):
            continue
        before, after = describe(existing), describe(row)
        if before == after and (
            not related or _first(existing, related) == _first(row, related)
        ):
            continue
        reason = ""
        if rid and (rid not in initial or pos is None):
            reason = "The saved row no longer exists. Add it manually if needed."
        elif not rid and pos is None and not formset.can_add_rows:
            reason = "This entry cannot be added here."
        elif _first(row, "DELETE") and not formset.can_delete:
            reason = "You cannot remove this entry."
        elif related and _first(row, related):
            try:
                fields[related].clean(_first(row, related))
            except forms.ValidationError:
                reason = "This item is unavailable. Choose a replacement in the editor."
        item = f"{prefix}:{index}"
        title = capfirst(str(inline.verbose_name))
        if rid in initial and not related:
            title += " · " + str(initial[rid].instance)
        changes.append(
            dict(key=item, label=title, current=before, earlier=after, reason=reason)
        )
        if item not in selected or reason:
            continue
        if pos is None:
            # Reuse an empty form before growing the formset. Never replace an existing row.
            pos = next(
                (
                    i
                    for i, r in current.items()
                    if not identity(r) and related and not _first(r, "DELETE")
                ),
                None,
            )
            if pos is None:
                try:
                    pos = int(_first(base, prefix + "-TOTAL_FORMS"))
                except ValueError:
                    raise BadRequest("Invalid form count") from None
                if not 0 <= pos < formset.absolute_max:
                    raise BadRequest("Too many related entries")
                base[prefix + "-TOTAL_FORMS"] = [str(pos + 1)]
            current[pos] = row
        for name in [*fields, "DELETE"]:
            if (
                name in (pk, formset.fk.name)
                or name == "DELETE"
                and not formset.can_delete
            ):
                continue
            full = f"{prefix}-{pos}-{name}"
            if name in row:
                base[full] = row[name]
            else:
                base.pop(full, None)


def compare(admin, request, obj, working, version, conflict, source, kind, context):
    """Use the current server record as baseline. Preview is always a read-only operation."""
    origin = [admin.opts.model_name, str(obj.pk), str(request.user.pk)]
    salt = "studio.compare"
    previous = request.POST.get("_compare_token")
    if kind == "tab":
        if "_preview_selection" in request.POST and not previous:
            raise BadRequest("Missing comparison")
        if previous:
            try:
                payload = signing.loads(previous, salt=salt)
            except signing.BadSignature as exc:
                raise BadRequest("Invalid comparison") from exc
            if payload["origin"] != origin:
                raise BadRequest("This comparison belongs to another editor or record.")
            earlier = payload["fields"]
        else:
            earlier = admin.editor_values(request, obj)
        stamp = "tab"
    else:
        earlier = source.fields
        stamp = source.updated_at.isoformat()
    token = (
        signing.dumps(dict(origin=origin, fields=earlier), salt=salt, compress=True)
        if kind == "tab"
        else ""
    )
    # A fresh GET-shaped request keeps Django from saving or binding the original POST.
    fresh = copy(request)
    fresh.method = "GET"
    fresh.GET = QueryDict(mutable=True)
    for key in ("studio", "workspace", "_changelist_filters"):
        if key in request.GET:
            fresh.GET[key] = request.GET[key]
    fresh.POST = QueryDict()
    form = admin.get_form(fresh, obj, change=True)(instance=obj)
    base = _initial(form)
    use_copy = bool(working and not conflict and kind != "shared")
    if use_copy:
        overlay = working.fields
        if "title" in overlay:
            base = {k: v for k, v in base.items() if k in overlay}
        base.update(overlay)
    selected = set(request.POST.getlist("_take"))
    reviewing = request.method == "POST" and "_preview_selection" in request.POST
    outdated = reviewing and (
        request.POST.get("_compare_version") != version
        or request.POST.get("_compare_source") != stamp
    )
    if outdated:
        selected.clear()
        messages.warning(
            request,
            "The saved version or recovery changed. Compare again before continuing.",
        )
    changes = []
    fields = dict(form.fields)
    if admin.opts.model_name == "post":
        fields["_editorial_note"] = forms.CharField(label="Revision note")
    for name, field in fields.items():
        if field.disabled:
            continue
        keys = (
            [name + s for s in field.widget.widgets_names]
            if isinstance(field.widget, forms.MultiWidget)
            else [name]
        )
        if not any(k in earlier for k in keys) and not (
            "title" in earlier
            and isinstance(field, (forms.BooleanField, forms.ModelMultipleChoiceField))
        ):
            continue

        def display(values):
            return _label(field, [v for k in keys for v in values.get(k, [])])

        if all(base.get(k) == earlier.get(k) for k in keys):
            continue
        before, after = display(base), display(earlier)
        if before == after and (
            not isinstance(field, forms.ModelChoiceField)
            or base.get(name) == earlier.get(name)
        ):
            continue
        changes.append(
            dict(
                key=name,
                label="Article text"
                if name == "content_markdown"
                else capfirst(field.label or name),
                current=before,
                earlier=after,
            )
        )
        if name in selected:
            for key in keys:
                if key in earlier:
                    base[key] = earlier[key]
                else:
                    base.pop(key, None)
    for cls, inline in admin.get_formsets_with_inlines(fresh, obj):
        prefix = cls.get_default_prefix()
        if (
            prefix + "-TOTAL_FORMS" not in earlier
            or not inline.has_change_permission(fresh, obj)
            or not cls.form.base_fields
        ):
            continue
        fs = cls(**admin.get_formset_kwargs(fresh, obj, inline, prefix))
        fs.can_add_rows = inline.has_add_permission(fresh, obj)
        if prefix + "-TOTAL_FORMS" not in base:
            for group in [fs.management_form, *fs.forms]:
                for key, values in _initial(group).items():
                    base[group.add_prefix(key)] = values
        _inline_diffs(fs, inline, base, earlier, selected, changes)
    if (
        reviewing
        and not outdated
        and not selected <= {row["key"] for row in changes if not row.get("reason")}
    ):
        messages.warning(
            request, "Some selections are unavailable. Review the differences again."
        )
    elif reviewing and not outdated:
        data = QueryDict(mutable=True)
        for key, values in base.items():
            data.setlist(key, values)
        context["comparison_preview"] = True
        context["desk_conflict"] = bool(conflict)
        if conflict:
            context["rebase"] = signing.dumps([*origin, version], salt="studio.rebase")
        context.update(admin.recovery_context(fresh, obj, version))
        if kind == "private":
            # Keep an outdated snapshot intact until an explicit save succeeds.
            context.pop("snapshot", None)
            context["recovery_version"] = stamp
            context["pause_recovery"] = True
        context["editorial_note"] = data.get("_editorial_note", "")
        fresh.desk_values = data
        return admin.changeform_view(fresh, str(obj.pk), extra_context=context)
    return render(
        request,
        "admin/engine/post/compare.html",
        {
            **admin.admin_site.each_context(request),
            "title": "Compare edits",
            "opts": admin.opts,
            "object": obj,
            "changes": changes,
            "kind": kind,
            "version": version,
            "stamp": stamp,
            "token": token,
            "source": source,
            "use_copy": use_copy,
            "conflict": conflict,
            "stale": kind == "tab",
            "candidate": {
                "shared": "Shared working copy",
                "discarded": "Discarded copy",
                "private": "Private recovery",
                "tab": "Your submission",
            }[kind],
        },
    )
