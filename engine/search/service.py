"""Shared ranking and visibility for the palette, results page, API and Library."""

import re
from datetime import datetime, time, timedelta
from urllib.parse import quote

from django.contrib.auth import get_user_model
from django.contrib.postgres.lookups import Unaccent
from django.contrib.postgres.search import SearchQuery, SearchRank, TrigramSimilarity
from django.db.models import Case, Count, F, FloatField, Q, TextField, Value, When
from django.db.models.functions import (
    Cast,
    Coalesce,
    Concat,
    ExtractYear,
    Lower,
    NullIf,
    Trim,
)
from django.urls import reverse
from django.utils import timezone

from engine.models import Category, Page, Post, PostCitation, Series, Source, Tag
from engine.publication import live_posts

from .parser import parse_query, resolve_tag_aliases
from .passages import destination, fold, highlight, passage_links

GROUPS = {
    "posts": "Article",
    "sources": "Source",
    "tags": "Tag",
    "categories": "Category",
    "series": "Series",
    "pages": "Page",
}
SCOPES = {
    "all": tuple(GROUPS),
    "articles": ("posts",),
    "sources": ("sources",),
    "topics": ("tags", "categories", "series"),
}
SOURCE_FILTERS = {"source_author", "source_year", "venue", "type", "min_cited"}


def staff(user):
    return bool(user and user.is_authenticated and (user.is_staff or user.is_superuser))


def text_query(text):
    return SearchQuery(Unaccent(Value(text)), search_type="websearch", config="english")


def rank(query):
    # A plain string would turn the stored tsvector back into unweighted text.
    return Coalesce(SearchRank(F("search_vector"), query), Value(0.0))


def boost(*conditions):
    return Case(
        *(When(q, then=Value(float(weight))) for q, weight in conditions),
        default=Value(0.0),
    )


def identity(term):
    key = term.removeprefix("@")
    doi = re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", "", term, flags=re.I)
    from engine.models import CitationAlias

    return (
        Q(citation_key__iexact=key)
        | Q(doi__iexact=doi, doi__gt="")
        | Q(pk__in=CitationAlias.objects.filter(key__iexact=key).values("source_id"))
    )


def match_sources(qs, term):
    """The caller supplies the visibility boundary, including the Library's."""
    parsed = parse_query(term)
    raw = parsed.plain
    query = text_query(term)
    exact = identity(raw) if raw and not term.startswith("-") else Q(pk__isnull=True)
    match = Q(search_vector=query)
    if raw and (parsed.simple or term == f'"{raw}"'):
        match |= (
            exact
            | Q(title__unaccent__icontains=raw)
            | Q(container_title__unaccent__icontains=raw)
        )
        if key := raw.removeprefix("@"):
            match |= Q(citation_key__icontains=key)
    return qs.filter(match).annotate(
        search_rank=rank(query)
        + boost(
            (exact, 12),
            (Q(title__unaccent__iexact=raw), 8),
            (Q(title__unaccent__icontains=raw), 2),
        )
    )


def source_rows(term, user, filters):
    visible = (
        Q(post_citations__post__is_deleted=False)
        if staff(user)
        else live_posts("post_citations__post__")
    )
    qs = Source.objects.filter(visible).annotate(
        cited_count=Count("post_citations", distinct=True)
    )
    if author := filters.get("source_author"):
        qs = qs.alias(names=Cast("authors", TextField()))
        for part in author.split():
            qs = qs.filter(names__unaccent__icontains=part)
    if year := filters.get("source_year"):
        qs = qs.filter(**{"issued_date__date-parts__0__0": year})
    if venue := filters.get("venue"):
        qs = qs.filter(container_title__unaccent__icontains=venue)
    if kind := filters.get("type"):
        qs = qs.filter(source_type=kind)
    if minimum := filters.get("min_cited"):
        qs = qs.filter(cited_count__gte=minimum)
    if term:
        return match_sources(qs, term)
    return qs.annotate(search_rank=Value(0.0))


def search_sources(query_str, limit=5, user=None):
    if not query_str or not query_str.strip():
        return Source.objects.none()
    return source_rows(query_str.strip(), user, {}).order_by(
        "-search_rank", "-cited_count", "pk"
    )[:limit]


def filtered_posts(parsed, filters, user):
    qs = Post.objects.all() if staff(user) else Post.objects.published().public()
    fields = parsed.fields
    for title in fields.get("title", []):
        qs = qs.filter(title__unaccent__icontains=title)
    for key in fields.get("cites", []):
        qs = qs.filter(citations__source__in=Source.objects.filter(identity(key)))
    for label in fields.get("category", []):
        qs = qs.filter(
            Q(categories__name__unaccent__iexact=label)
            | Q(categories__slug__iexact=label)
        )
    for label in fields.get("series", []):
        qs = qs.filter(
            Q(series__title__unaccent__icontains=label) | Q(series__slug__iexact=label)
        )
    if tags := fields.get("tag"):
        slugs = resolve_tag_aliases(tags)
        if not slugs:
            return Post.objects.none(), True
        qs = qs.filter(tags__slug__in=slugs)
    authors = fields.get("author", []) + (
        [filters["author"]] if filters.get("author") else []
    )
    for name in authors:
        people = (
            get_user_model()
            .objects.alias(
                byline=Coalesce(
                    NullIf(
                        Trim(Concat("first_name", Value(" "), "last_name")), Value("")
                    ),
                    "username",
                )
            )
            .filter(byline__unaccent__icontains=name)
        )
        qs = qs.filter(Q(author__in=people) | Q(co_authors__in=people))
    for key, column in {
        "tags": "tags__slug__in",
        "categories": "categories__slug__in",
        "completion": "completion_status__in",
        "series": "series__slug__in",
        "year": "published_at__year",
    }.items():
        if key in filters:
            qs = qs.filter(**{column: filters[key]})
    if start := filters.get("date_from"):
        qs = qs.filter(
            published_at__gte=timezone.make_aware(datetime.combine(start, time.min))
        )
    if end := filters.get("date_to"):
        qs = qs.filter(
            published_at__lt=timezone.make_aware(
                datetime.combine(end + timedelta(days=1), time.min)
            )
        )
    # Keep joins out of the ranking, counts and facets.
    if fields or filters:
        qs = Post.objects.filter(pk__in=qs.order_by().values("pk"))
    return qs, False


def article_rows(base, parsed):
    if not parsed.tokens:
        return base.annotate(search_rank=Value(0.0))
    raw = parsed.plain
    query = text_query(parsed.fulltext_query)
    match = Q(search_vector=query, render_pending=False)
    if parsed.simple and raw:
        # Allow title prefixes, tag synonyms and citation keys before a full word is typed.
        match |= Q(title__unaccent__icontains=raw)
        match |= Q(tags__is_active=True, tags__aliases__alias__unaccent__iexact=raw)
        match |= Q(citations__source__in=Source.objects.filter(identity(raw)))
        if " " in raw:
            match |= Q(title__unaccent__icontains=raw.replace(" ", ""))
    qs = base.filter(pk__in=base.filter(match).order_by().values("pk"))
    return qs.annotate(
        search_rank=rank(query)
        + boost(
            (Q(title__unaccent__iexact=raw), 9), (Q(title__unaccent__icontains=raw), 4)
        )
    )


def topic_rows(model, column, raw, user):
    visible = Q(posts__is_deleted=False) if staff(user) else live_posts("posts__")
    qs = model.objects.active() if model is Tag else model.objects.all()
    match = Q(**{column + "__unaccent__icontains": raw})
    if model is Tag:
        match |= Q(aliases__alias__unaccent__icontains=raw)
    return (
        qs.filter(visible)
        .filter(match)
        .annotate(
            post_count=Count("posts", distinct=True),
            search_rank=boost((Q(**{column + "__unaccent__iexact": raw}), 1.0))
            + Value(0.1),
        )
    )


def get_facets(base):
    ids = base.order_by().values("pk")

    def options(model, field):
        qs = model.objects.active() if model is Tag else model.objects.all()
        return list(
            qs.filter(posts__in=ids)
            .values(field, "slug")
            .annotate(count=Count("posts", distinct=True))
            .order_by("-count", field)[:30]
        )

    return {
        "tags": options(Tag, "name"),
        "categories": options(Category, "name"),
        "series": options(Series, "title"),
        "years": list(
            base.filter(published_at__isnull=False)
            .values(year=ExtractYear("published_at"))
            .annotate(count=Count("pk"))
            .order_by("-year")
        ),
        "completion_statuses": [
            {"status": row["completion_status"], "count": row["count"]}
            for row in base.values("completion_status")
            .annotate(count=Count("pk"))
            .order_by("-count")
        ],
    }


def page_ids(queries, scope, sort, offset, limit):
    # One globally paginated list. Only project IDs and order keys in the UNION.
    rows = []
    for group in SCOPES[scope]:
        if group not in queries:
            continue
        name = "name" if group in {"tags", "categories"} else "title"
        order = {
            "score": Cast("search_rank", FloatField()),
            "alphabetical": Lower(name),
            "kind": Value(group),
        }
        if sort.startswith("date-"):
            order["pub"] = (
                F("published_at")
                if group == "posts"
                else Value(None, output_field=Post._meta.get_field("published_at"))
            )
        if sort == "cited":
            order["mentions"] = F("cited_count") if group == "sources" else Value(0)
        rows.append(queries[group].order_by().values("pk", **order))
    if not rows:
        return []
    ordering = {
        "title": ["alphabetical"],
        "date-newest": [F("pub").desc(nulls_last=True)],
        "date-oldest": [F("pub").asc(nulls_last=True)],
        "cited": ["-mentions"],
    }.get(sort, [])
    combined = rows[0].union(*rows[1:], all=True) if len(rows) > 1 else rows[0]
    return list(
        combined.order_by(*ordering, "-score", "kind", "alphabetical", "pk")[
            offset : offset + limit
        ]
    )


def citations_for(sources, user, quick):
    by_key = {s.pk: [] for s in sources}
    if not by_key:
        return by_key
    qs = PostCitation.objects.filter(source_id__in=by_key)
    if not staff(user):
        qs = qs.filter(live_posts("post__"))
    fields = ["source_id", "post__slug", "post__title", "source__citation_key"]
    if not quick:
        fields.extend(
            [
                "post__search_document__occurrences",
                "post__render_pending",
                "post__search_document__generation",
                "post__render_generation",
            ]
        )
    qs = qs.order_by("source_id", "-post__published_at", "pk")
    if quick:
        qs = qs.distinct("source_id")
    for row in qs.values(*fields):
        key = row["source__citation_key"]
        url = reverse("post-detail", args=[row["post__slug"]])
        entries = by_key[row["source_id"]]
        targets = (
            []
            if quick
            or row["post__render_pending"]
            or row["post__search_document__generation"]
            != row["post__render_generation"]
            else (row["post__search_document__occurrences"] or {}).get(key, [])
        )
        entries.append(
            dict(
                title=row["post__title"],
                url=url + "#ref-" + key,
                links=[url + "#" + quote(t, safe="") for t in targets],
            )
        )
    return by_key


def serialize(group, obj, parsed, quick, citations):
    terms = parsed.fields.get("source", []) + parsed.terms
    raw = fold(" ".join(terms))
    title = obj.name if group in {"tags", "categories"} else obj.title
    data = dict(
        group=group,
        label=GROUPS[group],
        title=title,
        marked_title=highlight(title, terms + parsed.fields.get("title", [])),
        rank=round(float(obj.search_rank), 4),
    )
    if group == "posts":
        links = (
            []
            if quick
            else passage_links(obj, getattr(obj, "search_document", None), terms)
        )
        reason = (
            "Title"
            if raw and raw in fold(title)
            else links[0]["kind"]
            if links
            else "Title"
            if parsed.fields.get("title")
            else "Byline"
            if parsed.fields.get("author")
            else "Citation"
            if parsed.fields.get("cites")
            else "Article"
        )
        data.update(
            slug=obj.slug,
            url=obj.get_absolute_url(),
            target=destination(obj.get_absolute_url(), terms),
            reason=reason,
            passages=links,
            snippet=links[0]["snippet"]
            if links
            else highlight((obj.subtitle or obj.description or "")[:210], terms),
            published_at=obj.published_at.isoformat() if obj.published_at else None,
            completion_status=obj.completion_status,
            reading_time=obj.reading_time_minutes,
            series=dict(
                title=obj.series.title,
                slug=obj.series.slug,
                url=obj.series.get_absolute_url(),
            )
            if obj.series_id
            else None,
        )
        if not quick:
            data.update(
                tags=[
                    dict(name=t.name, slug=t.slug)
                    for t in obj.tags.all()
                    if t.is_active
                ],
                categories=[
                    dict(name=t.name, slug=t.slug) for t in obj.categories.all()
                ],
            )
    elif group == "sources":
        citing = citations[obj.pk]
        if not citing:
            return
        reason = "Source"
        if raw and raw.removeprefix("@") == obj.citation_key:
            reason = "Citation key"
        elif obj.doi and raw.endswith(obj.doi.lower()):
            reason = "DOI"
        elif raw and any(
            raw
            in fold(
                " ".join(
                    str(person.get(k) or "") for k in ("given", "family", "literal")
                )
            )
            for person in (obj.authors or [])
            if isinstance(person, dict)
        ):
            reason = "Cited author"
        elif raw and raw in fold(obj.container_title or ""):
            reason = "Venue"
        data.update(
            reason=reason,
            author=obj.first_author,
            year=obj.year,
            type=obj.get_source_type_display(),
            venue=obj.container_title,
            citation_key=obj.citation_key,
            library_url=reverse("source-detail", args=[obj.citation_key]),
            url=citing[0]["url"],
            cited_count=obj.cited_count,
            citing=citing,
        )
    elif group == "pages":
        data.update(
            slug=obj.slug,
            url="/" if obj.slug == "home-intro" else "/" + obj.slug + "/",
            title=obj.title or obj.slug,
        )
    else:
        data.update(
            url=obj.get_absolute_url(),
            slug=obj.slug,
            post_count=obj.post_count,
            description=(obj.description or "")[:200],
        )
        if group != "series":
            data["name"] = title
    return data


def build_search_results(
    query_string,
    filters=None,
    sort="relevance",
    limit=20,
    offset=0,
    user=None,
    scope="all",
    quick=False,
):
    filters = filters or {}
    parsed = parse_query(query_string)
    scoped = parsed.fields.get("source")
    fields = set(parsed.fields) - {"source"}
    source_term = " ".join([*(scoped or []), parsed.fulltext_query]).strip()
    has_query = bool(query_string.strip())
    articles = bool(fields or parsed.tokens or filters.keys() - SOURCE_FILTERS)
    sources = bool(source_term or SOURCE_FILTERS.intersection(filters))
    groups = {key: [] for key in GROUPS}
    counts = dict.fromkeys(GROUPS, 0)
    queries = {}
    suggestion = None
    unknown = False
    if articles and not scoped and (not quick or scope in ("all", "articles")):
        base, unknown = filtered_posts(parsed, filters, user)
        posts = article_rows(base, parsed)
        term = parsed.plain
        if (
            parsed.simple
            and len(term) >= 3
            and not unknown
            and not re.search(r"[@/:]", term)
            and not posts.exists()
        ):
            fuzzy = base.annotate(
                search_rank=TrigramSimilarity(Unaccent("title"), fold(term))
            ).filter(search_rank__gt=0.18)
            suggestion = (
                fuzzy.order_by("-search_rank", "pk")
                .values_list("title", flat=True)
                .first()
            )
            if suggestion:
                posts = fuzzy
        if not unknown:
            queries["posts"] = posts
    if sources and not fields:
        queries["sources"] = source_rows(source_term, user, filters)
    if (
        has_query
        and not parsed.fields
        and parsed.plain
        and (parsed.simple or parsed.fulltext_query == f'"{parsed.plain}"')
    ):
        for key, model, column in [
            ("tags", Tag, "name"),
            ("categories", Category, "name"),
            ("series", Series, "title"),
        ]:
            queries[key] = topic_rows(model, column, parsed.plain, user)
        queries["pages"] = (
            Page.objects.filter(is_active=True, slug__in=("home-intro", "about"))
            .filter(
                Q(title__unaccent__icontains=parsed.plain)
                | Q(content__unaccent__icontains=parsed.plain)
            )
            .annotate(search_rank=boost((Q(title__unaccent__iexact=parsed.plain), 5)))
        )
    facets = {
        key: []
        for key in ("tags", "categories", "series", "years", "completion_statuses")
    }
    if not quick:
        for key, qs in queries.items():
            counts[key] = qs.count()
        if counts["posts"] and scope in ("all", "articles"):
            facets = get_facets(queries["posts"])
    totals = {key: sum(counts[k] for k in groupset) for key, groupset in SCOPES.items()}
    if quick:
        offset, limit = 0, 5
    rows = page_ids(queries, scope, sort, offset, limit + int(quick))
    more = len(rows) > limit if quick else offset + limit < totals[scope]
    rows = rows[:limit]
    objects = {}
    for key, qs in queries.items():
        ids = [r["pk"] for r in rows if r["kind"] == key]
        if not ids:
            continue
        if key == "posts":
            qs = qs.select_related("series").defer(
                "content_markdown",
                "content_html_cached",
                "abstract_html",
                "search_vector",
            )
            if not quick:
                qs = qs.select_related("search_document").prefetch_related(
                    "tags", "categories"
                )
        if key == "sources":
            qs = qs.defer("search_vector", "zotero_raw", "csl_json")
        objects[key] = {obj.pk: obj for obj in qs.filter(pk__in=ids)}
    citations = citations_for(objects.get("sources", {}).values(), user, quick)
    items = []
    for row in rows:
        group = row["kind"]
        obj = objects[group].get(row["pk"])
        if obj is None:
            continue
        data = serialize(group, obj, parsed, quick, citations)
        if data:
            items.append(data)
            groups[group].append(data)
    if quick:
        counts = {k: len(v) for k, v in groups.items()}
        totals = {key: sum(counts[k] for k in subset) for key, subset in SCOPES.items()}
    return dict(
        query=query_string,
        total=counts["posts"],
        scope=scope,
        counts=counts,
        totals=totals,
        items=items,
        results=groups,
        facets=facets,
        did_you_mean=suggestion if scope in ("all", "articles") else None,
        unknown_tag=unknown,
        quick=quick,
        counts_exact=not quick,
        truncated=None if quick else {k: counts[k] > len(v) for k, v in groups.items()},
        has_more=more,
        offset=offset,
        limit=limit,
    )
