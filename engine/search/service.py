"""
Core search logic.

Provides full-text search, fuzzy matching, tag/page search, and faceted filtering.
"""

import re
from datetime import datetime, time, timedelta

from django.contrib.postgres.search import (
    SearchHeadline,
    SearchQuery,
    SearchRank,
    TrigramSimilarity,
)
from django.db.models import Count, F, Q, Value
from django.db.models.functions import Coalesce, ExtractYear, NullIf
from django.utils import timezone

from engine.models import Category, Page, Post, PostCitation, Series, Source, Tag
from engine.publication import live_posts

from .parser import parse_query, resolve_tag_aliases

# Patterns to strip residual markdown/Pandoc syntax from snippets.
# Applied only when content_html_cached is empty and raw markdown is used.
_MD_CLEANUP = [
    (re.compile(r"\{\.[\w-]+\}"), ""),  # Pandoc attributes: {.class-name}
    (re.compile(r"\{#[\w-]+\}"), ""),  # Pandoc id attrs: {#id-name}
    (re.compile(r"\{[^}]*\}"), ""),  # Any remaining brace attributes
    (re.compile(r"\[([^\]]*)\]\([^)]*\)"), r"\1"),  # [text](url) → text
    (re.compile(r"\[([^\]]*)\]"), r"\1"),  # [text] → text (ref links)
    (re.compile(r"[*_]{1,3}([^*_]+)[*_]{1,3}"), r"\1"),  # bold/italic
    (re.compile(r"`([^`]+)`"), r"\1"),  # inline code
    (re.compile(r"#{1,6}\s+"), ""),  # headings
    (re.compile(r"^\s*[-*+]\s+", re.MULTILINE), ""),  # list markers
    (re.compile(r"^\s*\d+\.\s+", re.MULTILINE), ""),  # ordered list markers
    (re.compile(r"\s{2,}"), " "),  # collapse whitespace
]


def _clean_snippet(snippet):
    """Strip markdown syntax and sanitize HTML from a snippet, preserving <mark> tags."""
    if not snippet:
        return snippet
    # Sanitize: allow only <mark> tags (from SearchHeadline) to prevent XSS
    # when the snippet source is raw markdown rather than pre-sanitized HTML.
    import nh3

    snippet = nh3.clean(snippet, tags={"mark"}, attributes={}, link_rel=None)
    for pattern, replacement in _MD_CLEANUP:
        snippet = pattern.sub(replacement, snippet)
    return snippet.strip()


# Pages whose content is embedded elsewhere rather than served at /{slug}/.
_PAGE_URL_OVERRIDES = {
    "home-intro": "/",
}


def _page_url(slug):
    """Return the URL for a Page, respecting overrides for embedded pages."""
    return _PAGE_URL_OVERRIDES.get(slug, f"/{slug}/")


def _base_post_queryset(user=None):
    """Return base queryset respecting visibility rules."""
    if user and user.is_authenticated and (user.is_staff or user.is_superuser):
        return (
            Post.all_objects.filter(is_deleted=False)
            .select_related("author", "series")
            .prefetch_related("tags", "categories")
        )
    return (
        Post.objects.published()
        .public()
        .select_related("author", "series")
        .prefetch_related("tags", "categories")
    )


def search_posts(
    parsed_query, filters=None, sort="relevance", limit=20, offset=0, user=None
):
    """
    Full-text search against Post.search_vector.

    Returns (queryset, total_count) where queryset is annotated with rank and snippet.
    """
    filters = filters or {}
    qs = _base_post_queryset(user)

    has_fulltext = bool(parsed_query.fulltext_query.strip())

    if has_fulltext:
        query = SearchQuery(
            parsed_query.fulltext_query,
            search_type="websearch",
            config="english",
        )
        qs = qs.filter(search_vector=query)
        # Prefer rendered HTML for clean snippets; fall back to raw markdown
        # if content_html_cached is empty (not yet rendered by Celery).
        snippet_source = Coalesce(
            NullIf("content_html_cached", Value("")),
            "content_markdown",
        )
        qs = qs.annotate(
            rank=SearchRank("search_vector", query),
            snippet=SearchHeadline(
                snippet_source,
                query,
                config="english",
                start_sel="<mark>",
                stop_sel="</mark>",
                max_words=35,
                min_words=15,
                max_fragments=3,
            ),
        )
    else:
        qs = qs.annotate(
            rank=Value(0.0),
            snippet=Value(""),
        )

    qs = _apply_filters(qs, parsed_query, filters)
    qs = _order(qs, sort, has_fulltext)
    total = qs.count()
    return qs[offset : offset + limit], total, qs


def _apply_filters(qs, parsed_query, filters):
    # Apply field-scoped filters from parsed query
    if parsed_query.title_filters:
        title_q = Q()
        for t in parsed_query.title_filters:
            title_q |= Q(title__icontains=t)
        qs = qs.filter(title_q)

    if parsed_query.tag_filters:
        tag_slugs = resolve_tag_aliases(parsed_query.tag_filters)
        if tag_slugs:
            qs = qs.filter(tags__slug__in=tag_slugs)

    if parsed_query.category_filters:
        cat_q = Q()
        for c in parsed_query.category_filters:
            cat_q |= Q(categories__name__iexact=c) | Q(categories__slug__iexact=c)
        qs = qs.filter(cat_q)

    if parsed_query.series_filters:
        series_q = Q()
        for s in parsed_query.series_filters:
            series_q |= Q(series__title__icontains=s) | Q(series__slug__iexact=s)
        qs = qs.filter(series_q)

    if parsed_query.author_filters:
        author_q = Q()
        for a in parsed_query.author_filters:
            author_q |= (
                Q(author__username__icontains=a)
                | Q(author__first_name__icontains=a)
                | Q(author__last_name__icontains=a)
            )
        qs = qs.filter(author_q)

    # Apply additional filters from query params
    if filters.get("tags"):
        qs = qs.filter(tags__slug__in=filters["tags"])

    if filters.get("categories"):
        qs = qs.filter(categories__slug__in=filters["categories"])

    if filters.get("date_from"):
        qs = qs.filter(
            published_at__gte=timezone.make_aware(
                datetime.combine(filters["date_from"], time.min)
            )
        )

    if filters.get("date_to"):
        qs = qs.filter(
            published_at__lt=timezone.make_aware(
                datetime.combine(filters["date_to"] + timedelta(days=1), time.min)
            )
        )

    if filters.get("completion"):
        qs = qs.filter(completion_status__in=filters["completion"])

    if filters.get("year"):
        qs = qs.filter(published_at__year=filters["year"])

    return qs.distinct()


def _order(qs, sort, has_fulltext):
    if sort == "date-newest":
        qs = qs.order_by("-published_at")
    elif sort == "date-oldest":
        qs = qs.order_by("published_at")
    elif sort == "title":
        qs = qs.order_by("title")
    else:
        # Relevance (default)
        if has_fulltext:
            qs = qs.order_by("-rank", "-published_at")
        else:
            qs = qs.order_by("-published_at")

    return qs.order_by(*qs.query.order_by, "pk")


def search_posts_fuzzy(query_str, limit=5, user=None):
    """
    Fuzzy search fallback using trigram similarity on title.

    Used when full-text search returns 0 results.
    """
    if not query_str or not query_str.strip():
        return Post.objects.none(), None

    qs = _base_post_queryset(user)
    qs = (
        qs.annotate(similarity=TrigramSimilarity("title", query_str))
        .filter(similarity__gt=0.15)
        .order_by("-similarity")[:limit]
    )

    results = list(qs)
    did_you_mean = results[0].title if results else None
    return results, did_you_mean


def _visible_post_filter(user=None):
    """Return a Q filter for counting only visible posts."""
    if user and user.is_authenticated and (user.is_staff or user.is_superuser):
        return Q(posts__is_deleted=False)
    return live_posts("posts__")


def search_tags(query_str, limit=5, user=None):
    """Search active tags by name, including aliases."""
    if not query_str or not query_str.strip():
        return Tag.objects.none()

    qs = (
        Tag.objects.active()
        .annotate(similarity=TrigramSimilarity("name", query_str))
        .filter(Q(name__icontains=query_str) | Q(similarity__gt=0.3))
        .annotate(post_count=Count("posts", filter=_visible_post_filter(user)))
        .order_by("-similarity", "-usage_count")[:limit]
    )

    return qs


def search_categories(query_str, limit=5, user=None):
    """Search categories by name using trigram similarity."""
    if not query_str or not query_str.strip():
        return Category.objects.none()

    return (
        Category.objects.annotate(similarity=TrigramSimilarity("name", query_str))
        .filter(Q(name__icontains=query_str) | Q(similarity__gt=0.3))
        .annotate(post_count=Count("posts", filter=_visible_post_filter(user)))
        .order_by("-similarity", "-post_count")[:limit]
    )


def search_series(query_str, limit=5, user=None):
    """Search series by title using trigram similarity."""
    if not query_str or not query_str.strip():
        return Series.objects.none()

    return (
        Series.objects.annotate(similarity=TrigramSimilarity("title", query_str))
        .filter(Q(title__icontains=query_str) | Q(similarity__gt=0.3))
        .annotate(post_count=Count("posts", filter=_visible_post_filter(user)))
        .order_by("-similarity", "-post_count")[:limit]
    )


def _is_staff(user):
    return bool(user and user.is_authenticated and (user.is_staff or user.is_superuser))


def _visible_source_filter(user=None):
    """Q filter (on Source) limiting to sources cited in visible posts."""
    if _is_staff(user):
        return Q(post_citations__post__is_deleted=False)
    return live_posts("post_citations__post__")


def _visible_citing_post_filter(user=None):
    """Q filter (on PostCitation) limiting to citations in visible posts."""
    if _is_staff(user):
        return Q(post__is_deleted=False)
    return live_posts("post__")


def search_sources(query_str, limit=5, user=None):
    """
    Search the bibliography source library.

    Only sources cited in at least one visible post are returned — the
    uncited library is private (admin-only). Full-text search runs against
    Source.search_vector with an icontains fallback for unindexed rows.
    """
    if not query_str or not query_str.strip():
        return Source.objects.none()

    visible = _visible_source_filter(user)
    query = SearchQuery(query_str, search_type="websearch", config="english")

    return (
        Source.objects.filter(visible)
        .filter(
            Q(search_vector=query)
            | Q(doi__iexact=query_str.removeprefix("https://doi.org/"))
            | Q(citation_key__icontains=query_str)
            | Q(title__icontains=query_str)
            | Q(container_title__icontains=query_str)
        )
        .annotate(
            rank=Coalesce(SearchRank("search_vector", query), Value(0.0)),
            cited_count=Count("post_citations", filter=visible, distinct=True),
        )
        .order_by("-rank", "-cited_count", "-created_at")[:limit]
    )


def search_pages(query_str, limit=3):
    """Search active pages by title and content."""
    if not query_str or not query_str.strip():
        return Page.objects.none()

    return Page.objects.filter(is_active=True).filter(
        Q(title__icontains=query_str) | Q(content__icontains=query_str)
    )[:limit]


def get_facets(base_queryset):
    """Aggregate facets from a filtered post queryset."""
    # Tags: top 15 by count
    tags = (
        Tag.objects.active()
        .filter(posts__in=base_queryset)
        .annotate(count=Count("posts", filter=Q(posts__in=base_queryset)))
        .filter(count__gt=0)
        .order_by("-count")[:15]
    )

    # Categories with counts
    categories = (
        Category.objects.filter(posts__in=base_queryset)
        .annotate(count=Count("posts", filter=Q(posts__in=base_queryset)))
        .filter(count__gt=0)
        .order_by("-count")
    )

    # Years from published_at
    years = (
        base_queryset.filter(published_at__isnull=False)
        .annotate(year=ExtractYear("published_at"))
        .values("year")
        .annotate(count=Count("id"))
        .order_by("-year")
    )

    # Series with counts
    series = (
        Series.objects.filter(posts__in=base_queryset)
        .annotate(count=Count("posts", filter=Q(posts__in=base_queryset)))
        .filter(count__gt=0)
        .order_by("-count")
    )

    # Completion statuses with counts
    completion_statuses = (
        base_queryset.values("completion_status")
        .annotate(count=Count("id"))
        .filter(count__gt=0)
        .order_by("-count")
    )

    return {
        "tags": [{"name": t.name, "slug": t.slug, "count": t.count} for t in tags],
        "categories": [
            {"name": c.name, "slug": c.slug, "count": c.count} for c in categories
        ],
        "series": [
            {"title": s.title, "slug": s.slug, "count": s.count} for s in series
        ],
        "years": [{"year": y["year"], "count": y["count"]} for y in years],
        "completion_statuses": [
            {"status": cs["completion_status"], "count": cs["count"]}
            for cs in completion_statuses
        ],
    }


def build_search_results(
    query_string, filters=None, sort="relevance", limit=20, offset=0, user=None
):
    """
    Orchestrator: parses query, runs all sub-searches, assembles response dict.

    Falls back to fuzzy search if full-text returns 0 posts.
    """
    parsed = parse_query(query_string)

    if parsed.is_empty and not filters:
        return {
            "query": query_string,
            "total": 0,
            "results": {
                "posts": [],
                "tags": [],
                "categories": [],
                "series": [],
                "sources": [],
                "pages": [],
            },
            "facets": {
                "tags": [],
                "categories": [],
                "series": [],
                "years": [],
                "completion_statuses": [],
            },
            "did_you_mean": None,
        }

    # Run post search
    post_results, total, unsliced_qs = search_posts(
        parsed, filters, sort, limit, offset, user
    )

    did_you_mean = None
    if total == 0 and parsed.fulltext_query.strip():
        term = parsed.fulltext_query
        candidates = _apply_filters(_base_post_queryset(user), parsed, filters or {})
        fuzzy = candidates.annotate(rank=TrigramSimilarity("title", term)).filter(
            rank__gt=0.15
        )
        if fuzzy.exists():
            unsliced_qs = _order(fuzzy, sort, True)
            did_you_mean = unsliced_qs.first().title
        else:
            unsliced_qs = _order(
                candidates.filter(
                    Q(content_markdown__icontains=term) | Q(title__icontains=term)
                ),
                sort,
                False,
            )
        total = unsliced_qs.count()
        post_results = unsliced_qs[offset : offset + limit]

    posts_data = []
    source = post_results
    for post in source:
        post_data = {
            "title": post.title,
            "slug": post.slug,
            "url": post.get_absolute_url(),
            "snippet": _clean_snippet(getattr(post, "snippet", "")),
            "published_at": (
                post.published_at.isoformat() if post.published_at else None
            ),
            "tags": [{"name": t.name, "slug": t.slug} for t in post.tags.all()],
            "categories": [
                {"name": c.name, "slug": c.slug} for c in post.categories.all()
            ],
            "series": (
                {
                    "title": post.series.title,
                    "slug": post.series.slug,
                    "url": post.series.get_absolute_url(),
                }
                if post.series_id
                else None
            ),
            "completion_status": post.completion_status,
            "reading_time": post.reading_time_minutes,
            "rank": round(float(getattr(post, "rank", 0)), 4),
        }
        posts_data.append(post_data)

    # Search tags, categories, series, and pages (only for first page)
    raw_query = parsed.fulltext_query.strip() or query_string.strip()
    tags_data = []
    categories_data = []
    series_data = []
    sources_data = []
    pages_data = []
    if offset == 0 and raw_query:
        for tag in search_tags(raw_query, limit=5, user=user):
            tags_data.append(
                {
                    "name": tag.name,
                    "slug": tag.slug,
                    "url": f"/tags/{tag.slug}/",
                    "description": tag.description[:200] if tag.description else "",
                    "post_count": getattr(tag, "post_count", tag.usage_count),
                }
            )

        for cat in search_categories(raw_query, limit=5, user=user):
            categories_data.append(
                {
                    "name": cat.name,
                    "slug": cat.slug,
                    "url": cat.get_absolute_url(),
                    "description": cat.description[:200] if cat.description else "",
                    "post_count": getattr(cat, "post_count", 0),
                }
            )

        for s in search_series(raw_query, limit=5, user=user):
            series_data.append(
                {
                    "title": s.title,
                    "slug": s.slug,
                    "url": s.get_absolute_url(),
                    "description": s.description[:200] if s.description else "",
                    "post_count": getattr(s, "post_count", 0),
                }
            )

        source_hits = list(search_sources(raw_query, limit=5, user=user))
        if source_hits:
            # Keep the direct reference target alongside the library record.
            citing_post = {}
            citations = (
                PostCitation.objects.filter(source__in=source_hits)
                .filter(_visible_citing_post_filter(user))
                .select_related("post")
                .order_by(F("post__published_at").desc(nulls_last=True))
            )
            for pc in citations:
                citing_post.setdefault(pc.source_id, pc.post)
            for src in source_hits:
                post = citing_post.get(src.pk)
                if not post:
                    continue
                sources_data.append(
                    {
                        "citation_key": src.citation_key,
                        "title": src.title,
                        "author": src.first_author,
                        "year": src.year,
                        "type": src.get_source_type_display(),
                        "url": f"{post.get_absolute_url()}#ref-{src.citation_key}",
                        "library_url": f"/library/source/{src.citation_key}/",
                        "cited_count": getattr(src, "cited_count", 0),
                    }
                )

        for page in search_pages(raw_query, limit=3):
            pages_data.append(
                {
                    "title": page.title or page.slug,
                    "slug": page.slug,
                    "url": _page_url(page.slug),
                }
            )

    # Get facets from the base queryset (before pagination)
    facets = {
        "tags": [],
        "categories": [],
        "series": [],
        "years": [],
        "completion_statuses": [],
    }
    if total > 0:
        facets = get_facets(unsliced_qs)

    return {
        "query": query_string,
        "total": total,
        "results": {
            "posts": posts_data,
            "tags": tags_data,
            "categories": categories_data,
            "series": series_data,
            "sources": sources_data,
            "pages": pages_data,
        },
        "facets": facets,
        "did_you_mean": did_you_mean,
    }
