"""One validated request and one renderer for links, live results and previews."""

from datetime import date
from time import perf_counter
from urllib.parse import urlencode

from django.http import JsonResponse
from django.shortcuts import render
from django.urls import reverse
from django.utils.decorators import method_decorator
from django.views import View
from django.views.decorators.cache import never_cache
from django.views.generic import TemplateView
from django_ratelimit.decorators import ratelimit

from engine.mixins import SEOContextMixin
from engine.models import Post, SourceType

from .parser import parse_query
from .service import SCOPES, build_search_results

FILTER_NAMES = {
    "author": "Article author",
    "tags": "Tag",
    "categories": "Category",
    "series": "Series",
    "completion": "Status",
    "year": "Article year",
    "date_from": "From",
    "date_to": "Through",
    "source_author": "Cited author",
    "source_year": "Source year",
    "venue": "Venue",
    "type": "Source type",
    "min_cited": "Minimum citations",
}
SORTS = {
    "relevance": "Relevance",
    "date-newest": "Newest article",
    "date-oldest": "Oldest article",
    "title": "Title",
    "cited": "Most cited",
}


def search_options(params):
    filters = {}
    for key in FILTER_NAMES:
        raw = params.get(key, "").strip()
        if not raw:
            continue
        if len(raw) > 160 or "\x00" in raw:
            raise ValueError
        if key in ("tags", "categories", "series", "completion"):
            values = [v.strip() for v in raw.split(",") if v.strip()]
            if (
                not values
                or key == "completion"
                and set(values) - set(Post.CompletionStatus.values)
            ):
                raise ValueError
            filters[key] = values
        elif key in ("date_from", "date_to"):
            filters[key] = date.fromisoformat(raw)
            if not 2 <= filters[key].year <= 9998:
                raise ValueError
        elif key in ("year", "source_year", "min_cited"):
            filters[key] = int(raw)
            if (
                not (1 if key == "min_cited" else 2)
                <= filters[key]
                <= (1000000 if key == "min_cited" else 9998)
            ):
                raise ValueError
        elif key == "type" and raw not in SourceType.values:
            raise ValueError
        else:
            filters[key] = raw
    if filters.get("date_from", date.min) > filters.get("date_to", date.max):
        raise ValueError

    def bounded(key, default, minimum, maximum):
        try:
            return min(max(int(params.get(key, default)), minimum), maximum)
        except ValueError:
            return default

    sort = params.get("sort", "relevance")
    scope = params.get("scope", "all")
    return dict(
        filters=filters,
        sort=sort if sort in SORTS else "relevance",
        scope=scope if scope in SCOPES else "all",
        limit=bounded("limit", 20, 1, 50),
        offset=bounded("offset", 0, 0, 100000),
    )


def search(request, quick):
    q = request.GET.get("q", "").strip()
    if len(q) > 256 or "\x00" in q or len(q.split()) > 40:
        raise ValueError
    options = search_options(request.GET)
    start = perf_counter()
    data = build_search_results(q, user=request.user, quick=quick, **options)
    data["sort"] = options["sort"]
    request.search_duration = round(1000 * (perf_counter() - start), 1)
    return data, options


@method_decorator(never_cache, name="dispatch")
@method_decorator(
    ratelimit(key="ip", rate="60/m", method="GET", block=True), name="dispatch"
)
class SearchAPIView(View):
    def get(self, request):
        try:
            data, _ = search(request, request.GET.get("quick") == "1")
        except ValueError:
            return JsonResponse(
                {"error": "Check search length, dates, year and filters."}, status=400
            )
        return JsonResponse(
            data, headers={"Server-Timing": f"search;dur={request.search_duration}"}
        )


def result_context(request, quick):
    data, opts = search(request, quick)
    scope = opts["scope"]
    offset, limit = opts["offset"], opts["limit"]
    total = data["totals"][scope]
    params = {key: request.GET[key].strip() for key in opts["filters"]}
    params.update(q=data["query"], scope=scope, sort=opts["sort"], limit=limit)

    def url(**changes):
        query = {**params, **changes}
        defaults = {"scope": "all", "sort": "relevance", "limit": 20}
        encoded = urlencode(
            {k: v for k, v in query.items() if v and v != defaults.get(k)}
        )
        return reverse("search") + ("?" + encoded if encoded else "")

    active = [(FILTER_NAMES[k], params[k], url(**{k: None})) for k in opts["filters"]]
    parsed = parse_query(data["query"])
    correction = None
    if data["did_you_mean"]:
        prefix = " ".join(f'{k}:"{v}"' for k, vs in parsed.fields.items() for v in vs)
        correction = url(q=(prefix + " " + data["did_you_mean"]).strip())
    return dict(
        query=data["query"],
        search_results=data,
        quick=quick,
        params=params,
        active=active,
        corrections_url=correction,
        full_url=url(),
        scope=scope,
        sorts=SORTS,
        types=SourceType.choices,
        statuses=Post.CompletionStatus.choices,
        tabs=[(k, k.title(), data["totals"][k], url(scope=k)) for k in SCOPES],
        total=total,
        first=offset + 1,
        last=offset + len(data["items"]),
        previous=url(offset=max(0, offset - limit)) if offset else None,
        following=url(offset=offset + limit) if data["has_more"] else None,
        reset=url(q="", scope="all"),
        reset_filters=url(**dict.fromkeys(opts["filters"])),
        searched=bool(data["query"] or active),
    )


@method_decorator(never_cache, name="dispatch")
@method_decorator(
    ratelimit(key="ip", rate="60/m", method="GET", block=True), name="dispatch"
)
class SearchPageView(SEOContextMixin, TemplateView):
    template_name = "search.html"
    seo_title = "Search"

    def get(self, request, *args, **kwargs):
        fragment = request.headers.get("X-Search-View")
        quick = fragment == "quick"
        try:
            context = result_context(request, quick)
        except ValueError:
            return render(
                request,
                "search/results.html" if fragment else self.template_name,
                {
                    "invalid": True,
                    "query": request.GET.get("q", "")[:256],
                    "seo_noindex": True,
                },
                status=400,
            )
        if fragment in ("quick", "results"):
            response = render(request, "search/results.html", context)
        else:
            page = self.get_context_data(**context)
            page["seo_noindex"] = True
            response = self.render_to_response(page)
        response["Server-Timing"] = f"search;dur={request.search_duration}"
        return response
