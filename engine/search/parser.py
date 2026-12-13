"""Keep the order of phrases, OR and exclusions in PostgreSQL web searches."""

import re
from dataclasses import dataclass, field

from django.db.models import Q

from engine.models import Tag

TOKEN = re.compile(
    r'(?:(title|tag|author|category|series|cites|source):)?(-?"[^"]+"|\S+)', re.I
)


@dataclass
class ParsedQuery:
    fields: dict = field(default_factory=dict)
    tokens: list = field(default_factory=list)

    @property
    def fulltext_query(self):
        return " ".join(self.tokens)

    @property
    def terms(self):
        return list(
            dict.fromkeys(
                t.strip('"')
                for t in self.tokens
                if t.strip('"') and not t.startswith("-") and t.upper() != "OR"
            )
        )

    @property
    def plain(self):
        return " ".join(self.terms)

    @property
    def simple(self):
        return self.plain == self.fulltext_query


def parse_query(raw_query):
    parsed = ParsedQuery()
    for token in TOKEN.finditer(raw_query.strip()):
        name, value = token.groups()
        if name:
            parsed.fields.setdefault(name.lower(), []).append(value.strip('"'))
        else:
            parsed.tokens.append(value)
    return parsed


def resolve_tag_aliases(names):
    query = Q()
    for name in names:
        query |= (
            Q(name__unaccent__iexact=name)
            | Q(slug__iexact=name)
            | Q(aliases__alias__unaccent__iexact=name)
        )
    return (
        list(
            Tag.objects.active().filter(query).values_list("slug", flat=True).distinct()
        )
        if names
        else []
    )
