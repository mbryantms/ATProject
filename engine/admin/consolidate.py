"""Reviewed, atomic changes to shared research and taxonomy records."""

import hashlib
import json

from django.contrib import admin, messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone

from engine.markdown.lint import citation_positions
from engine.models import (
    Category,
    CitationAlias,
    EditorRecovery,
    Page,
    PageFeaturedCategory,
    PageFeaturedTag,
    PageFurtherReading,
    PageWorkingCopy,
    Post,
    PostCitation,
    PostFurtherReading,
    PostWorkingCopy,
    Source,
    SourceFile,
    Tag,
    TopicRedirect,
    ZoteroProposal,
)
from engine.render_queue import request_render


def stamp(*parts):
    return hashlib.sha256(
        json.dumps(parts, sort_keys=True, default=str).encode()
    ).hexdigest()


def topic_redirect(topic, slug):
    field = topic._meta.model_name
    TopicRedirect.objects.filter(**{field: topic}, slug=topic.slug).delete()
    if slug and slug != topic.slug:
        TopicRedirect.objects.update_or_create(
            slug=slug, **{field + "__isnull": False}, defaults={field: topic}
        )


class MergePermission:
    def has_merge_permission(self, request):
        return self.has_change_permission(request) and self.has_delete_permission(
            request
        )


class TopicTools(MergePermission):
    def save_model(self, request, obj, form, change):
        previous = (
            self.model.objects.filter(pk=obj.pk).values_list("slug", flat=True).first()
            if change
            else None
        )
        super().save_model(request, obj, form, change)
        topic_redirect(obj, previous)

    @admin.action(description="Merge two topics · review impact", permissions=["merge"])
    def merge_topics(self, request, queryset):
        return consolidate(self, request, queryset, "merge_topics")


def storage_refs(old):
    """Detect both foreign keys and hidden inline IDs saved by Django formsets."""
    field = old._meta.model_name
    direct = {Tag: "tags", Category: "categories"}.get(type(old))
    inline_ids = {}
    for table, owner, text in links_for(old):
        if text:
            prefix = table._meta.get_field(owner).remote_field.get_accessor_name()
            ids = table.objects.filter(**{field: old}).values_list("pk", flat=True)
            inline_ids.setdefault(prefix, set()).update(map(str, ids))
    for table in (PostWorkingCopy, PageWorkingCopy, EditorRecovery):
        for data in table.objects.values_list("fields", flat=True).iterator():
            for key, values in data.items():
                if not isinstance(values, list):
                    values = [values]
                if key == direct or key.endswith("-" + field):
                    if str(old.pk) in map(str, values):
                        return True
                if key.endswith("-id") and inline_ids.get(
                    key.rsplit("-", 2)[0], set()
                ).intersection(map(str, values)):
                    return True
    return False


def source_impact(records):
    ids = [r.pk for r in records]
    keys = {r.citation_key for r in records}
    keys.update(
        CitationAlias.objects.filter(source_id__in=ids).values_list("key", flat=True)
    )
    posts = set(
        PostCitation.objects.filter(source_id__in=ids).values_list("post_id", flat=True)
    )
    posts.update(
        PostFurtherReading.objects.filter(source_id__in=ids).values_list(
            "post_id", flat=True
        )
    )
    pages = set(
        PageFurtherReading.objects.filter(source_id__in=ids).values_list(
            "page_id", flat=True
        )
    )
    for model, fields, affected in [
        (Post, ("content_markdown", "abstract"), posts),
        (Page, ("content",), pages),
    ]:
        for pk, *texts in model.objects.values_list("pk", *fields).iterator():
            if any(
                key in keys
                for text in texts
                for key, _, _ in citation_positions(text or "")
            ):
                affected.add(pk)
    files = list(
        SourceFile.objects.filter(source_id__in=ids)
        .order_by("pk")
        .values_list("pk", "source_id", "updated_at", "is_public")
    )
    return sorted(posts), sorted(pages), sorted(keys), files


def links_for(topic):
    if isinstance(topic, Source):
        return [
            (PostCitation, "post", "annotation"),
            (PostFurtherReading, "post", "note"),
            (PageFurtherReading, "page", "note"),
        ]
    if isinstance(topic, Tag):
        return [
            (Post.tags.through, "post", None),
            (PageFeaturedTag, "page", "display_title"),
        ]
    return [
        (Post.categories.through, "post", None),
        (PageFeaturedCategory, "page", "display_title"),
    ]


def move_links(old, new):
    field = old._meta.model_name
    for table, owner, text in links_for(old):
        for row in table.objects.select_for_update().filter(**{field: old}):
            match = table.objects.filter(
                **{field: new, owner + "_id": getattr(row, owner + "_id")}
            ).first()
            if not match:
                table.objects.filter(pk=row.pk).update(**{field: new})
                continue
            if text:
                before = getattr(match, text)
                other = getattr(row, text)
                if other and other != before:
                    if before and text == "display_title":
                        raise ValidationError(
                            "Resolve conflicting featured titles on the page first."
                        )
                    setattr(match, text, (before + "\n\n" + other).strip())
                order = "order" if text == "display_title" else "position"
                setattr(match, order, min(getattr(row, order), getattr(match, order)))
                match.save()
            row.delete()


def merge_sources(old, new):
    if (
        old.zotero_key
        and new.zotero_key
        and (old.zotero_library, old.zotero_key) != (new.zotero_library, new.zotero_key)
    ):
        raise ValidationError("Resolve the two Zotero identities before merging.")
    if ZoteroProposal.objects.filter(source__in=[old, new]).exists():
        raise ValidationError("Review pending Zotero changes before merging.")
    move_links(old, new)
    # Never widen reader access when a citation or file changes owner.
    SourceFile.objects.filter(source__in=[old, new], is_public=True).update(
        is_public=False,
        rights_checked_at=None,
        rights_checked_by=None,
        rights_note="",
        updated_at=timezone.now(),
    )
    old.files.update(
        source=new,
        rights_checked_at=None,
        rights_checked_by=None,
        rights_note="",
        updated_at=timezone.now(),
    )
    old.former_keys.update(source=new)
    Source.all_objects.filter(merged_into=old).update(merged_into=new)
    CitationAlias.objects.create(key=old.citation_key, source=new)
    if not new.zotero_key and old.zotero_key:
        new.zotero_library = old.zotero_library
        # A pending job targets the old record ID. Surface it for a targeted retry.
        new.zotero_pdf_issue = (
            "lookup" if old.zotero_pdf_issue == "pending" else old.zotero_pdf_issue
        )
        new.zotero_key, new.zotero_raw, new.zotero_version = (
            old.zotero_key,
            old.zotero_raw,
            old.zotero_version,
        )
    old.zotero_key = ""
    old.zotero_library = ""
    old.zotero_pdf_issue = ""
    old.archive_consent = False
    for field in (
        "doi",
        "isbn",
        "issn",
        "pmid",
        "authors",
        "editors",
        "translators",
        "issued_date",
        "publisher",
        "publisher_place",
        "volume",
        "issue",
        "page",
        "edition",
        "container_title",
        "abstract",
        "language",
        "url",
        "accessed_date",
    ):
        if not getattr(new, field):
            setattr(new, field, getattr(old, field))
    if old.note and old.note != new.note:
        new.note = (new.note + "\n\n" + old.note).strip()
    old.merged_into = new
    old.is_deleted = True
    old.deleted_at = timezone.now()
    old.save()
    new.archive_consent = False
    new.save()


def merge_topics(old, new):
    if isinstance(new, Tag) and not new.is_active:
        raise ValidationError("Choose an active tag as the destination.")
    current = new
    seen = {old.pk}
    while current:
        if current.pk in seen:
            raise ValidationError("Move the destination outside this branch first.")
        seen.add(current.pk)
        current = current.parent
    move_links(old, new)
    old.children.update(parent=new, updated_at=timezone.now())
    kind = old._meta.model_name
    TopicRedirect.objects.filter(**{kind: old}).update(**{kind: new})
    topic_redirect(new, old.slug)
    if isinstance(old, Tag):
        old.aliases.update(tag=new)
        new.update_usage_count()
    old.delete()


@transaction.atomic
def consolidate(model_admin, request, queryset, action):
    model = model_admin.model
    is_source = model is Source
    rename = action == "rename_key"
    permitted = (
        model_admin.has_change_permission
        if rename
        else model_admin.has_merge_permission
    )
    if not permitted(request):
        raise PermissionDenied
    records = list(
        model._base_manager.select_for_update()
        .filter(pk__in=queryset.values("pk"))
        .order_by("pk")[:3]
    )
    if len(records) != (1 if rename else 2) or any(
        getattr(r, "is_deleted", False) for r in records
    ):
        model_admin.message_user(
            request,
            "Select one active source to rename."
            if rename
            else "Select two active records to merge.",
            level=messages.ERROR,
        )
        return
    new = next(
        (r for r in records if str(r.pk) == request.POST.get("keep")), records[0]
    )
    old = records[-1] if new == records[0] else records[0]
    key = request.POST.get("key", "").strip()
    context = {
        **admin.site.each_context(request),
        "title": "Rename citation key"
        if rename
        else "Merge " + str(model._meta.verbose_name_plural),
        "records": records,
        "keep": new,
        "old": old,
        "key": key,
        "rename": rename,
        "action": action,
        "source": is_source,
        "back": reverse("admin:engine_" + model._meta.model_name + "_changelist"),
    }
    impact = []
    relations = []
    for table, owner, _ in links_for(old):
        rows = list(
            table.objects.filter(**{old._meta.model_name + "__in": records})
            .order_by("pk")
            .values()
        )
        relations.append(rows)
        label = {
            PostCitation: "Citation links",
            PostFurtherReading: "Article reading lists",
            PageFurtherReading: "Page reading lists",
            PageFeaturedCategory: "Featured categories",
            PageFeaturedTag: "Featured tags",
        }.get(table, "Post assignments")
        impact.append((label, len(rows)))
    blockers = []
    if is_source:
        posts, pages, keys, files = source_impact(records)
        impact.extend(
            [
                ("Articles to refresh", len(posts)),
                ("Pages to refresh", len(pages)),
                ("Archive files", len(files)),
                ("Sharing enabled", sum(row[-1] for row in files)),
                ("Keys retained", ", ".join(keys)),
            ]
        )
        if request.user.has_perm("engine.view_post") or request.user.has_perm(
            "engine.change_post"
        ):
            context["posts"] = Post.objects.filter(pk__in=posts).only("pk", "title")
        if request.user.has_perm("engine.view_page") or request.user.has_perm(
            "engine.change_page"
        ):
            context["pages"] = Page.objects.filter(pk__in=pages).only("pk", "title")
        relations.extend([posts, pages, keys, files])
        if (
            not rename
            and files
            and not request.user.has_perm("engine.change_sourcefile")
        ):
            model_admin.message_user(
                request,
                "These sources have archived files. Ask an editor with change access to research files to merge them.",
                level=messages.ERROR,
            )
            return
    else:
        children = list(
            model.objects.filter(parent__in=records)
            .order_by("pk")
            .values_list("pk", "parent_id", "name")
        )
        relations.append(children)
        impact.append(("Child topics", len(children)))
    if not rename and (request.POST.get("preview") or request.POST.get("confirm")):
        if storage_refs(old):
            blockers.append(
                "A saved working copy or recovery still selects the retiring record. Update the selection there before merging."
            )
        if is_source and ZoteroProposal.objects.filter(source__in=records).exists():
            blockers.append("Resolve pending Zotero changes before merging.")
        if (
            is_source
            and old.zotero_key
            and new.zotero_key
            and (old.zotero_library, old.zotero_key)
            != (new.zotero_library, new.zotero_key)
        ):
            blockers.append(
                "Review the two different Zotero identities before merging."
            )
    token = stamp(
        action, key, new.pk, [(r.pk, r.updated_at) for r in records], relations
    )
    context.update(impact=impact, token=token, blockers=blockers)
    if request.POST.get("preview") or request.POST.get("confirm"):
        try:
            if rename:
                Source._meta.get_field("citation_key").clean(key, new)
                if (
                    not key
                    or Source.all_objects.filter(citation_key=key).exists()
                    or CitationAlias.objects.filter(key=key).exists()
                ):
                    raise ValidationError("Choose a new, unused citation key.")
            if request.POST.get("confirm") and request.POST.get("token") != token:
                raise ValidationError(
                    "The impact changed. Preview the current selection again."
                )
            if not blockers:
                context["reviewed"] = True
            if not blockers and request.POST.get("confirm"):
                with transaction.atomic():
                    summary = (
                        f"Rename {new.citation_key} to {key}"
                        if rename
                        else f"Merged {old} (ID {old.pk}) into {new}"
                    )
                    if rename:
                        CitationAlias.objects.create(source=new, key=new.citation_key)
                        new.citation_key = key
                        new.save()
                    elif is_source:
                        merge_sources(old, new)
                    else:
                        merge_topics(old, new)
                    if is_source:
                        # Source.save already queues linked records. Cover Markdown-only drafts too.
                        linked = set(
                            PostCitation.objects.filter(source=new).values_list(
                                "post_id", flat=True
                            )
                        )
                        linked.update(
                            PostFurtherReading.objects.filter(source=new).values_list(
                                "post_id", flat=True
                            )
                        )
                        for pk in sorted(set(posts) - linked):
                            request_render(pk, clear=True)
                        for page in Page.objects.select_for_update().filter(
                            pk__in=pages
                        ):
                            page.save(update_fields=["content_html"])
                    model_admin.log_change(request, new, summary)
                messages.success(request, summary)
                return redirect(context["back"])
        except ValidationError as exc:
            blockers.extend(exc.messages)
        except IntegrityError:
            blockers.append(
                "This change conflicts with another record. Review the identifiers and try again."
            )
    return render(request, "admin/operations/consolidate.html", context)
