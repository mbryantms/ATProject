"""Index the reader's edition. Do not parse HTML on the request path."""

import re
import unicodedata
from collections import defaultdict
from urllib.parse import quote, urlencode

from bs4 import BeautifulSoup
from django.contrib.postgres.lookups import Unaccent
from django.contrib.postgres.search import SearchVector
from django.db import transaction
from django.db.models import Value
from django.utils.html import escape, format_html

from engine.models import ArticleSearchDocument, Post


def fold(text):
    return "".join(
        c
        for c in unicodedata.normalize("NFD", text.lower())
        if not unicodedata.combining(c)
    )


def extract_document(html):
    soup = BeautifulSoup(html, "html.parser")
    occurrences = defaultdict(list)
    for link in soup.select("a.citation[data-citation-keys][id]"):
        for key in link["data-citation-keys"].split():
            occurrences[key].append(link["id"])

    for node in soup.select(
        "nav, button, svg, script, style, template, [hidden], [aria-hidden=true], .footnotes, .footnote-ref, .references, .further-reading, .sidenote-column, .article-contents, .copy-section-link-button, .reference-list, .metadata, .sr-only"
    ):
        node.decompose()
    for br in soup.find_all("br"):
        br.replace_with(" ")
    passages = []
    trail = []
    for node in soup.select(
        "h1,h2,h3,h4,h5,h6,p,li,caption,figcaption,dt,dd,td,th,pre,blockquote"
    ):
        if node.name in {
            "blockquote",
            "li",
            "dd",
            "td",
            "th",
            "figcaption",
        } and node.find(["p", "blockquote", "pre"]):
            continue
        if node.name == "li" and node.find(["ul", "ol"]):
            text = "".join(t for t in node.strings if t.find_parent("li") is node)
        else:
            text = node.get_text()
        text = " ".join(text.split())
        if not text:
            continue
        heading = node.name.startswith("h")
        if heading:
            level = int(node.name[1])
            while trail and trail[-1][0] >= level:
                trail.pop()
            trail.append((level, text, node.get("id", "")))
        caption = node.name in {"figcaption", "caption"} or node.find_parent(
            "figcaption"
        )
        # Suppress machine-readable examples from search excerpts.
        if re.search(r'"(?:date-parts|citationItems|citationID)"\s*:', text):
            continue
        passages.append(
            dict(
                anchor=trail[-1][2] if trail else "",
                path=[t[1] for t in trail],
                text=text,
                kind="Heading" if heading else "Caption" if caption else "Passage",
            )
        )
    return dict(passages=passages, occurrences=dict(occurrences))


def post_vector(document):
    def vector(field, weight):
        return SearchVector(Unaccent(field), weight=weight, config="english")

    lines = document["passages"]
    headings = " ".join(p["text"] for p in lines if p["kind"] == "Heading")
    body = " ".join(p["text"] for p in lines if p["kind"] != "Heading")
    return (
        vector("title", "A")
        + vector("subtitle", "B")
        + vector("description", "B")
        + vector(Value(headings), "B")
        + vector("abstract", "C")
        + vector(Value(body), "D")
    )


def store_document(post, document):
    ArticleSearchDocument.objects.update_or_create(
        post_id=post.pk, defaults={"generation": post.render_generation, **document}
    )


def reindex(post):
    if post.render_pending:
        return 0
    document = extract_document(post.content_html_cached)
    with transaction.atomic():
        if not Post.objects.filter(
            pk=post.pk, render_generation=post.render_generation, render_pending=False
        ).update(search_vector=post_vector(document)):
            return 0
        store_document(post, document)
        return 1


def highlight(text, terms):
    """Only literal, escaped text and marks may reach the HTML renderer."""
    matches = list(spans(text, terms))
    chunks = []
    start = 0
    for left, right in matches:
        chunks.extend(
            (escape(text[start:left]), format_html("<mark>{}</mark>", text[left:right]))
        )
        start = right
    chunks.append(escape(text[start:]))
    return "".join(chunks)


def spans(text, terms):
    if not terms:
        return
    folded = fold(text)
    pattern = "|".join(re.escape(fold(t)) for t in terms if fold(t))
    if not pattern:
        return
    # Map decomposed accents back to the reader's original character offsets.
    offsets = None
    if len(folded) != len(text):
        offsets = [i for i, c in enumerate(text) for _ in fold(c)] + [len(text)]
    for m in re.finditer(pattern, folded):
        yield (offsets[m.start()], offsets[m.end()]) if offsets else m.span()


def passage_links(post, document, terms):
    if (
        not document
        or post.render_pending
        or document.generation != post.render_generation
        or not terms
    ):
        return []
    hits = []
    folded_terms = [word for t in terms if (word := fold(t))]
    if not folded_terms:
        return []
    for p in document.passages:
        text = p["text"]
        folded = fold(text)
        starts = [pos for term in folded_terms if (pos := folded.find(term)) >= 0]
        if not starts:
            continue
        first = min(starts)
        start = max(0, first - 75)
        if start and " " in text[start:first]:
            start = text.index(" ", start) + 1
        excerpt = (
            ("…" if start else "")
            + text[start : start + 205]
            + ("…" if len(text) > start + 205 else "")
        )
        score = len(starts)
        if p["kind"] == "Heading":
            score += 0.5
        hits.append((score, p, excerpt))
    hits.sort(key=lambda hit: -hit[0])
    result = []
    seen = set()
    for _, p, excerpt in hits:
        if p["anchor"] in seen:
            continue
        seen.add(p["anchor"])
        result.append(
            dict(
                path=" › ".join(p["path"]) or "Introduction",
                kind=p["kind"],
                snippet=highlight(excerpt, terms),
                url=destination(post.get_absolute_url(), terms, p["anchor"]),
            )
        )
        if len(result) == 4:
            break
    return result


def destination(url, terms, anchor=""):
    params = urlencode([("highlight", term) for term in terms])
    return (
        url
        + ("?" + params if params else "")
        + ("#" + quote(anchor, safe="") if anchor else "")
    )


def occurrence_links(post, key):
    doc = getattr(post, "search_document", None)
    if not doc or post.render_pending or doc.generation != post.render_generation:
        return []
    return [
        destination(post.get_absolute_url(), [], anchor)
        for anchor in doc.occurrences.get(key, [])
    ]
