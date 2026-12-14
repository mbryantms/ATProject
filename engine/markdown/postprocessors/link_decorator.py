"""Decorate Markdown links using the same local icon catalog as the CSS build."""

import json
from urllib.parse import urlsplit

from django.conf import settings
from django.template.loader import render_to_string
from django.utils.http import is_same_domain

from .utils import get_shared_soup, soup_to_html

_CATALOG = json.loads(
    (settings.BASE_DIR / "frontend/link-icons.json").read_text(encoding="utf-8")
)
_SVG_ICONS = _CATALOG["local"] | _CATALOG["brands"] | _CATALOG["symbols"]
_FILE_ICONS = {
    extension: name
    for name, extensions in _CATALOG["files"].items()
    for extension in extensions.split()
}
# Index exact host labels once. More specific hosts (e.g. Scholar) win.
_HOST_ICONS = {}
_PATH_ICONS = {}
for _name, _targets in _SVG_ICONS.items():
    for _target in _targets.split():
        _host, _, _path = _target.partition("/")
        if _path:
            _PATH_ICONS.setdefault(_host, {})[_path] = _name
        else:
            _HOST_ICONS[_host] = _name


def _get_domain_icon(hostname: str, path: str = "") -> str | None:
    """Match only complete labels and, optionally, the first path segment."""
    segment = path.lstrip("/").partition("/")[0]
    if len(hostname) > 253:
        return None
    while hostname:
        if name := _PATH_ICONS.get(hostname, {}).get(segment):
            return name
        if name := _HOST_ICONS.get(hostname):
            return name
        hostname = hostname.partition(".")[2]
    return None


def _get_file_icon(path: str) -> str | None:
    filename = path.rpartition("/")[2]
    _, dot, extension = filename.rpartition(".")
    return _FILE_ICONS.get(extension.lower()) if dot else None


def catalog_entries():
    """The public reference and editor both follow the build catalog."""
    entries = []
    for key, hosts in (_SVG_ICONS | {"EPUB": ""}).items():
        extensions = _CATALOG["files"].get(key, "")
        group = "Sites"
        if extensions:
            group = "Files"
        elif key in _CATALOG["symbols"]:
            group = "Subjects"
        entries.append(
            {
                "key": key,
                "label": _CATALOG["labels"].get(key, key.replace("-", " ").title()),
                "group": group,
                "summary": " · ".join(
                    filter(
                        None, [" ".join("." + ext for ext in extensions.split()), hosts]
                    )
                )
                or "Manual use",
            }
        )
    return sorted(entries, key=lambda item: item["label"].casefold())


def link_decorator(html: str, context: dict) -> str:
    """Apply external-link behavior independently of the author's icon choice."""
    soup = get_shared_soup(html, context)
    for link in soup.find_all("a", href=True):
        href = link["href"].strip()
        if not href or href.startswith(("#", "?")):
            continue
        try:
            url = urlsplit(href)
            hostname = (url.hostname or "").lower().rstrip(".")
        except ValueError:
            continue
        if url.scheme not in {"", "http", "https"} or (url.scheme and not hostname):
            continue

        classes = link.get("class", [])
        external = hostname and not any(
            is_same_domain(hostname, host) for host in settings.ALLOWED_HOSTS
        )
        if external:
            link["target"] = "_blank"
            link["rel"] = list(
                dict.fromkeys([*link.get("rel", []), "noopener", "noreferrer"])
            )
            if "external-link" not in classes:
                link["class"] = [*classes, "external-link"]

        if "icon-not" in classes:
            link.attrs.pop("data-link-icon", None)
            link.attrs.pop("data-link-icon-type", None)
            continue
        # Keep explicitly typed custom icons, including legacy text markers.
        name = link.get("data-link-icon")
        if name and link.get("data-link-icon-type"):
            continue
        if name not in _SVG_ICONS and name != "EPUB":
            link.attrs.pop("data-link-icon", None)
            link.attrs.pop("data-link-icon-type", None)
            name = _get_file_icon(url.path)
            if not name and external:
                name = _get_domain_icon(hostname, url.path)
        if (
            name
            and link.get_text(strip=True)
            and not link.find(["img", "svg", "video", "picture"])
        ):
            link["data-link-icon"] = name
            link["data-link-icon-type"] = "text,sans,quad" if name == "EPUB" else "svg"

    # Expand one empty fenced block after sanitization. Never turn user
    # content into template code, or replace a block containing prose.
    result = soup_to_html(context, soup)
    if "link-icon-catalog" in result and not (
        context.get("fragment") or context.get("is_abstract")
    ):
        for block in soup.select("div.link-icon-catalog"):
            if block.get_text(strip=True) or block.find(True):
                continue
            reference = render_to_string(
                "components/link_icon_catalog.html", {"icons": catalog_entries()}
            )
            return result.replace(str(block), reference, 1)
    return result


def link_decorator_default(html: str, context: dict) -> str:
    return link_decorator(html, context)
