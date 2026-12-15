"""
Preprocessor that resolves asset references to actual URLs.

Converts:
    ![Alt](@asset:my-diagram)      → ![Alt](/media/assets/2024/01/diagram.jpg)
    ![Alt](@my-alias)              → ![Alt](/media/assets/2024/01/diagram.jpg)
"""

import re


def resolve_asset_keys(text: str, context: dict) -> str:
    """
    Resolve @asset: and @alias references to actual asset URLs.

    Args:
        text: Markdown text with asset references
        context: May contain a ``content_object`` (Page or Post) or legacy
            ``post`` key. Global asset references work without either.

    Returns:
        Markdown with resolved asset URLs
    """
    # Lazy import to avoid circular import
    from engine.models import Asset

    owner = context.get("content_object") or context.get("post")
    attachments = getattr(owner, "_editor_assets", None)
    if attachments is None:
        attachments = ()
        if getattr(owner, "pk", None):
            relation = getattr(owner, "post_assets", None) or getattr(
                owner, "page_assets", None
            )
            if relation is not None:
                attachments = relation.select_related("asset")
    alias_map = {row.alias: row for row in attachments if row.alias}
    attached = {row.asset.key: row for row in attachments}
    # Pattern for @asset:key or @alias
    # Matches: ![alt](@asset:key) or ![alt](@alias) or [text](@asset:key)
    # Allow uppercase, lowercase, digits, hyphens, and underscores in keys
    pattern = r"(!?\[([^\]]*)\]\(@)(asset:)?([a-zA-Z0-9_-]+)(\?[^\)]*)?\)"

    keys = {match.group(4) for match in re.finditer(pattern, text)}
    # Never cache approval across renders. One lookup also covers bare keys.
    by_key = Asset.available().in_bulk(keys, field_name="key") if keys else {}

    def replace_asset_ref(match):
        # Group 0: entire match
        # Group 1: optional ! + [ + text + ](@
        # Group 2: text inside brackets (alt/link text)
        # Group 3: optional "asset:"
        # Group 4: asset key
        # Group 5: optional query params
        is_image = match.group(0).startswith("!")  # Check if it's an image
        link_text = match.group(2)  # Alt text or link text
        is_global = match.group(3) == "asset:"  # Has @asset: prefix
        key = match.group(4)  # Asset key or alias
        query_params = match.group(5) or ""  # Optional ?width=800

        row = None if is_global else alias_map.get(key)
        asset = row.asset if row else by_key.get(key)
        if not asset or not asset.is_available or not asset.file:
            return match.group(0)
        row = row or attached.get(key)
        alt_text = (row.get_alt_text() if row else asset.alt_text) or link_text
        asset_metadata = {"caption": row.get_caption() if row else asset.caption}

        # Build asset URL with data attributes for postprocessor
        # Store metadata in data attributes for later processing
        asset_url = asset.file.url

        # Parse query parameters
        params = {}
        if query_params:
            for param in query_params[1:].split("&"):  # Skip leading ?
                if "=" in param:
                    k, v = param.split("=", 1)
                    params[k] = v

        # Add special marker for postprocessor with metadata
        # Format: ![alt](URL#asset-data:key:type:width:height:caption:display_width=800)
        metadata_str = f"#asset-data:{asset.key}:{asset.asset_type}"

        if asset.width:
            metadata_str += f":{asset.width}"
        if asset.height:
            metadata_str += f":{asset.height}"
        if asset_metadata.get("caption"):
            # URL-encode caption
            import urllib.parse

            caption_encoded = urllib.parse.quote(asset_metadata["caption"])
            metadata_str += f":caption={caption_encoded}"

        # Add query params to metadata
        # Map 'width' and 'height' params to 'display_width' and 'display_height'
        for k, v in params.items():
            if k == "width":
                metadata_str += f":display_width={v}"
            elif k == "height":
                metadata_str += f":display_height={v}"
            else:
                metadata_str += f":{k}={v}"

        # Return with or without ! depending on whether it's an image reference
        prefix = "!" if is_image else ""
        return f"{prefix}[{alt_text}]({asset_url}{metadata_str})"

    return re.sub(pattern, replace_asset_ref, text)


def asset_resolver_default(text: str, context: dict) -> str:
    """
    Default configuration for asset_resolver.

    Register this in PREPROCESSORS.
    """
    return resolve_asset_keys(text, context)
