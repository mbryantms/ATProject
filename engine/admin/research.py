"""Staff library search, reference previews and non-writing metadata review."""

import json
import re
from html import unescape

from django.contrib.postgres.lookups import Unaccent
from django.contrib.postgres.search import SearchQuery
from django.core import signing
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Case, F, Func, Q, TextField, Value, When
from django.db.models.functions import Cast, Concat
from django.http import JsonResponse
from django.urls import reverse
from django.utils import timezone
from django.utils.html import strip_tags
from django.views.decorators.http import require_POST

from engine.bibliography import metadata_resolvers as metadata
from engine.bibliography.formatter import _resolve_style_name, format_citations
from engine.models import CitationAlias, SiteSettings, Source

SALT = "engine.review-source"
RESOLVERS = {
    "doi": "Crossref",
    "isbn": "Open Library",
    "url": "Web page",
    "title": "Manual entry",
}


def identify(text):
    text = text.strip()
    if text.startswith("[@") and text.endswith("]"):
        text = text[2:-1].split(",", 1)[0]
    return metadata.classify_identifier(text.removeprefix("@"))


def normalized(qs):
    def replace(field, pattern):
        return Func(
            field,
            Value(pattern),
            Value(""),
            Value("gi"),
            function="regexp_replace",
            output_field=TextField(),
        )

    return qs.alias(
        _isbn=replace("isbn", r"^isbn(?:-1[03])?:?\s*|[\s-]"),
        _doi=replace("doi", r"^\s*(?:https?://(?:dx\.)?doi\.org/|doi:)\s*|\s+$"),
    )


def identity(kind, value):
    match = Q(citation_key__iexact=value) | Q(
        pk__in=CitationAlias.objects.filter(key__iexact=value).values("source_id")
    )
    if kind == "doi":
        return match | Q(_doi__iexact=value) | Q(url__iexact="https://doi.org/" + value)
    if kind == "isbn":
        return match | Q(_isbn__iexact=value)
    if kind == "url":
        return match | Q(url=value)
    return match | Q(title__iexact=value)


def existing(kind, value):
    return (
        normalized(Source.objects.all())
        .filter(identity(kind, value))
        .order_by("pk")
        .first()
    )


def search_sources(qs, text, *, ranked=True):
    """Keep the caller's permission, trash and list filters intact."""
    kind, value = identify(text)
    if not value:
        return qs
    exact = identity(kind, value)
    qs = normalized(qs)
    title = Q(title__unaccent__icontains=value)
    matches = (
        exact
        | title
        | Q(citation_key__icontains=value)
        | Q(doi__icontains=value)
        | Q(url__icontains=value)
        | Q(_isbn__icontains=value)
    )
    if kind == "title":
        # The indexed vector includes published archive text. Also match partial
        # names, initials and years without relying on stemming of personal names.
        query = SearchQuery(Unaccent(Value(value)), config="english")
        matches |= Q(pk__in=Source.all_objects.filter(search_vector=query).values("pk"))
        people = Concat(
            Cast("authors", TextField()),
            Value(" "),
            Cast("editors", TextField()),
            Value(" "),
            Cast("translators", TextField()),
            output_field=TextField(),
        )
        qs = qs.alias(
            _names=Unaccent(people),
            _year=Cast(F("issued_date__date-parts__0__0"), TextField()),
        )
        terms = re.findall(r"\w+", value)
        if terms and len(terms) <= 12:
            metadata_match = Q()
            for term in terms:
                if len(term) == 1:
                    part = Q(_names__iregex=r'"\s*:\s*"[^"]*\m' + term)
                else:
                    part = Q(_names__icontains=Unaccent(Value(term)))
                metadata_match &= (
                    part
                    | Q(_year=term)
                    | Q(title__unaccent__icontains=term)
                    | Q(container_title__unaccent__icontains=term)
                    | Q(publisher__unaccent__icontains=term)
                )
            matches |= metadata_match
        matches |= Q(abstract__unaccent__icontains=value)
    qs = qs.filter(matches)
    if ranked:
        qs = qs.annotate(
            _priority=Case(
                When(citation_key__iexact=value, then=0),
                When(exact, then=1),
                When(citation_key__istartswith=value, then=2),
                When(title, then=3),
                default=4,
            )
        ).order_by("_priority", "citation_key")
    return qs


def payload(source, user):
    names = [
        str(person.get("family") or person.get("literal") or person.get("given"))
        for person in source.authors or []
        if isinstance(person, dict)
        and (person.get("family") or person.get("literal") or person.get("given"))
    ]
    return {
        "key": source.citation_key,
        "title": source.title[:500],
        "author": " & ".join(names) if len(names) <= 2 else names[0] + " et al.",
        "year": source.year or "",
        "venue": source.container_title or source.publisher,
        "type": source.get_source_type_display(),
        "edit": reverse("admin:engine_source_change", args=[source.pk])
        if source.pk
        and (
            user.has_perm("engine.view_source") or user.has_perm("engine.change_source")
        )
        else "",
    }


def autocomplete(request):
    if not request.user.is_staff:
        return JsonResponse({"results": []}, status=403)
    text = request.GET.get("q", "").strip()[:2000]
    qs = (
        search_sources(Source.objects.all(), text)
        if text
        else Source.objects.order_by("citation_key")
    )
    results = [
        payload(s, request.user)
        for s in qs.defer(
            "search_vector", "zotero_raw", "csl_json", "abstract", "note"
        )[:20]
    ]
    return JsonResponse(
        {"results": results, "can_add": request.user.has_perm("engine.add_source")}
    )


def reference(request):
    if not request.user.is_staff:
        return JsonResponse({}, status=403)
    key = request.GET.get("key", "").removeprefix("@")
    source = Source.objects.filter(
        Q(citation_key=key) | Q(former_keys__key=key)
    ).first()
    if not source:
        return JsonResponse({"error": "Source no longer available."}, status=404)
    style = (
        request.GET.get("style", "")
        or SiteSettings.objects.filter(pk=1)
        .values_list("default_citation_style", flat=True)
        .first()
        or "apa"
    )
    style = _resolve_style_name(
        style if re.fullmatch(r"[\w-]{1,100}", style) else "apa"
    )
    result = format_citations(
        [source.csl_json],
        [
            {
                "citationItems": [{"id": source.citation_key}],
                "properties": {"noteIndex": 1},
            }
        ],
        style=style,
    )
    entry = (
        result.bibliography[0][1]
        if result.bibliography
        else next(iter(result.citations), "")
    )
    return JsonResponse(
        {
            "reference": unescape(strip_tags(entry)).strip(),
            "style": style,
            "fallback": result.is_fallback,
        }
    )


def error(message, status=400):
    return JsonResponse({"error": message}, status=status)


@require_POST
def create_source(request):
    """Review without saving. A signed proposal pins the exact fields confirmed.

    Old editor clients still send a direct create request. All routes are
    wrapped by admin_view with staff and CSRF checks.
    """
    if not request.user.is_staff:
        return error("Forbidden", 403)
    try:
        data = json.loads(request.body)
    except ValueError, UnicodeError:
        return error("Invalid JSON body")
    if not isinstance(data, dict) or not isinstance(data.get("identifier"), str):
        return error("Provide an identifier.")
    text = data["identifier"].strip()
    if not text or len(text) > 2000 or "\x00" in text:
        return error("Enter a DOI, URL, ISBN or title up to 2,000 characters.")
    kind, value = identify(text)
    if not value:
        return error("Enter a DOI, URL, ISBN or title.")
    action = data.get("action", "create")
    if action not in ("create", "review", "lookup", "confirm"):
        return error("Unknown source action.")
    if action == "lookup" and (kind == "title" or data.get("field") != kind):
        return error("Check the identifier format and use the matching field.")
    match = existing(kind, value)
    if match and action != "lookup":
        return JsonResponse({**payload(match, request.user), "existing": True})
    if action == "confirm":
        try:
            ticket = signing.loads(str(data.get("ticket", "")), salt=SALT, max_age=900)
        except signing.BadSignature:
            return error("Review the source again. This proposal expired.")
        if ticket["user"] != request.user.pk or ticket["input"] != text:
            return error("Review this identifier again.")
        fields = ticket["fields"]
    elif kind == "title":
        fields = {"title": value}
    else:
        try:
            resolved = getattr(metadata, "resolve_" + kind)(value)
        except Exception:
            resolved = None
        if not resolved:
            return error(
                f"{RESOLVERS[kind]} returned no usable metadata. Check the identifier or enter details manually.",
                502,
            )
        proposed = Source(source_type="", language="")
        changed = metadata.apply_metadata_to_source(proposed, resolved)
        fields = {key: getattr(proposed, key) for key in changed}
        fields[kind] = value
    if not match:
        for field in ("doi", "isbn", "url"):
            if field != kind and isinstance(fields.get(field), str):
                match = existing(*identify(fields[field]))
                if match:
                    break
    if action == "lookup":
        return JsonResponse(
            {
                "fields": fields,
                "resolver": RESOLVERS[kind],
                "time": timezone.now().isoformat(),
                "match": payload(match, request.user) if match else None,
            }
        )
    if match:
        return JsonResponse({**payload(match, request.user), "existing": True})
    fields.setdefault("title", value)
    source = Source(**fields)
    try:
        source.full_clean()
    except ValidationError, TypeError, ValueError, AttributeError, KeyError:
        return error(
            "Check the returned metadata. Open Sources to enter or correct the details manually."
        )
    if action == "review":
        ticket = signing.dumps(
            {"user": request.user.pk, "input": text, "fields": fields},
            salt=SALT,
            compress=True,
        )
        return JsonResponse(
            {
                **payload(source, request.user),
                "fields": fields,
                "ticket": ticket,
                "resolver": RESOLVERS[kind],
                "existing": False,
            }
        )
    with transaction.atomic():
        # Recheck after network latency or a human review interval.
        match = existing(kind, value)
        if match:
            return JsonResponse({**payload(match, request.user), "existing": True})
        try:
            with transaction.atomic():
                source.save()
        except IntegrityError:
            match = existing(kind, value)
            if match:
                return JsonResponse({**payload(match, request.user), "existing": True})
            return error(
                "The source library changed. Review the identifier again.", 409
            )
    return JsonResponse(
        {**payload(source, request.user), "existing": False}, status=201
    )
