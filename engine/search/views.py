"""
Search views: API endpoint and search page.
"""

from datetime import date

from django.http import JsonResponse
from django.utils.decorators import method_decorator
from django.views import View
from django.views.generic import TemplateView
from django_ratelimit.decorators import ratelimit

from engine.mixins import SEOContextMixin

from .service import build_search_results


def search_options(params):
    filters = {}
    for key in ("tags", "categories", "completion"):
        if raw := params.get(key):
            filters[key] = [item.strip() for item in raw.split(",") if item.strip()]
    for key in ("date_from", "date_to"):
        if raw := params.get(key):
            filters[key] = date.fromisoformat(raw)
            if not 2 <= filters[key].year <= 9998:
                raise ValueError
    if filters.get("date_from", date.min) > filters.get("date_to", date.max):
        raise ValueError
    if raw := params.get("year"):
        filters["year"] = int(raw)
        if not 2 <= filters["year"] <= 9998:
            raise ValueError

    def bounded(key, default, minimum, maximum):
        try:
            return min(max(int(params.get(key, default)), minimum), maximum)
        except ValueError:
            return default

    sort = params.get("sort", "relevance")
    return dict(
        filters=filters,
        sort=sort if sort in ("date-newest", "date-oldest", "title") else "relevance",
        limit=bounded("limit", 20, 1, 50),
        offset=bounded("offset", 0, 0, 100000),
    )


class SearchAPIView(View):
    """
    GET /api/v1/search/

    Public search API. Anonymous users see only PUBLIC+PUBLISHED posts;
    staff users see everything.
    """

    @method_decorator(ratelimit(key="ip", rate="60/m", method="GET", block=True))
    def get(self, request):
        q = request.GET.get("q", "").strip()
        if not q:
            return JsonResponse(
                {
                    "query": "",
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
            )

        try:
            options = search_options(request.GET)
        except ValueError:
            return JsonResponse({"error": "Invalid date range or year."}, status=400)
        # A cached response can outlive a publication boundary or file withdrawal.
        results = build_search_results(q, user=request.user, **options)
        return JsonResponse(results)


@method_decorator(
    ratelimit(key="ip", rate="60/m", method="GET", block=True), name="dispatch"
)
class SearchPageView(SEOContextMixin, TemplateView):
    """
    GET /search/

    Server-renders initial results if ?q= is present.
    JS takes over for live search after page load.

    Rate-limited per IP: the ``?q=`` path runs the full ``build_search_results``
    pipeline (full-text + trigram fuzzy + facet aggregation) server-side, so an
    unthrottled endpoint would be an easy DoS lever. Mirrors the 60/m limit on
    :class:`SearchAPIView`.
    """

    template_name = "search.html"
    seo_title = "Search"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["seo_noindex"] = True
        q = self.request.GET.get("q", "").strip()
        context["query"] = q

        if q:
            try:
                options = search_options(self.request.GET)
            except ValueError:
                from django.core.exceptions import BadRequest

                raise BadRequest("Invalid search filters") from None
            context["search_results"] = build_search_results(
                q, **options, user=self.request.user
            )
        else:
            context["search_results"] = None

        return context
