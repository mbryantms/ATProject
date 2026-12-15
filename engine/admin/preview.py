"""Project editor values onto a transient document without running model saves."""

from types import SimpleNamespace

from django.core.exceptions import ValidationError
from django.template.loader import render_to_string
from django.utils import timezone

from engine.markdown.extensions.toc_extractor import extract_toc_from_html
from engine.models import Page, Post


def preview_owner(request, model_admin, owner, kind, content):
    document = owner or (Page() if kind == "page" else Post())
    data = request.POST
    metadata = {}
    if kind == "post":
        document.content_markdown = content
    else:
        document.content = content
    if data.get("editor_preview") == "1":
        # Use the actual admin widgets (including split dates and M2M fields)
        # without binding the ModelForm or allowing an invalid draft to save.
        fields = model_admin.get_form(request, owner, change=bool(owner)).base_fields
        for key in (
            "title",
            "show_toc",
            "hero_image_url",
            "og_image_url",
            "first_line_caps",
            "dropcap_style",
            "subtitle",
            "description",
            "abstract",
            "evidence_note",
            "correction",
            "completion_status",
            "certainty",
            "importance",
            "language",
            "citation_style",
            "published_at",
            "author",
            "co_authors",
            "series",
            "tags",
            "categories",
        ):
            field = fields.get(key)
            if not field:
                continue
            value = field.widget.value_from_datadict(data, {}, key)
            try:
                cleaned = field.clean(value)
            except ValidationError, ValueError, OverflowError:
                continue
            if key in {"tags", "categories", "co_authors"}:
                metadata[key] = cleaned
            else:
                setattr(document, key, cleaned)
    return document, metadata


def preview_document(document, metadata, html, citations, theme):
    from engine.markdown.renderer import render_markdown

    document.table_of_contents = extract_toc_from_html(html)
    is_post = isinstance(document, Post)
    data = {
        "preview_base": "admin/engine/preview_base.html",
        "preview_page": not is_post,
        "preview_theme": theme if theme in {"light", "dark"} else "light",
        "citations_count": citations,
        "toc_nodes": [],
        "toc_sections": [],
        "toc_supplements": [],
    }
    if document.show_toc:
        data["toc_nodes"] = (
            document.get_render_toc(citations_count=citations)
            if is_post
            else document.toc_tree
        )
        for node in data["toc_nodes"]:
            supplemental = (
                node["id"] in {"references", "footnotes", "further-reading"}
                and not node["children"]
            )
            data["toc_supplements" if supplemental else "toc_sections"].append(node)

    if is_post:
        for name in ("tags", "categories", "co_authors"):
            if name not in metadata:
                metadata[name] = getattr(document, name).all() if document.pk else None
        authors = [document.author] if document.author_id else []
        authors.extend(metadata.pop("co_authors") or [])
        data["byline"] = [user.get_full_name() or user.username for user in authors]
        data["show_updated"] = bool(
            document.published_at
            and document.updated_at
            and timezone.localdate(document.published_at)
            < timezone.localdate(document.updated_at)
        )
        word_count = document._compute_word_count(document.content_markdown)
        metadata.update(
            author=authors[0] if authors else None,
            series=document.series,
            published_at=document.published_at,
            updated_at=document.updated_at,
            subtitle=document.subtitle,
            description=document.description,
            correction=document.correction,
            importance=document.importance,
            certainty=document.certainty,
            completion_status=document.completion_status,
            completion_status_label=document.completion_status_label,
            word_count=word_count,
            reading_time_minutes=max(1, round(word_count / 225.0 + 0.0001)),
            evidence_note=document.evidence_note,
            abstract=document.abstract,
            abstract_html=render_markdown(
                document.abstract, context={"is_abstract": True, "preview_mathml": True}
            )
            if document.abstract
            else "",
        )
    data["post"] = SimpleNamespace(
        title=document.title
        or ("Untitled article" if is_post else document.slug or "Untitled page"),
        effective_dropcap_style=document.effective_dropcap_style,
        content_html_cached=html or " ",
        get_absolute_url="",
        **metadata,
    )
    return render_to_string("posts/post_detail.html", data)
