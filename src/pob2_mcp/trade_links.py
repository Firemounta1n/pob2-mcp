"""Offline trade links. The original PoB search always targets the English site."""

import base64
import gzip
import json
import re
from typing import Annotated
from urllib.parse import quote

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

# These are the links in the trade site's language picker. A locale is never a host.
_HOSTS = {
    "en": "www.pathofexile.com",
    "de": "de.pathofexile.com",
    "es": "es.pathofexile.com",
    "fr": "fr.pathofexile.com",
    "ja": "jp.pathofexile.com",
    "ko": "poe.kakaogames.com",
    "pt": "br.pathofexile.com",
    "ru": "ru.pathofexile.com",
    "th": "th.pathofexile.com",
}
BaseName = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=128, pattern=r"^[^\x00-\x1f]+$"),
]


class TradeLocale(BaseModel):
    """Optional extra browser link. Supply only base names verified on the target trade site."""

    model_config = ConfigDict(extra="forbid", strict=True)
    language: Annotated[str, Field(pattern=r"^[A-Za-z]{2,3}([_-][A-Za-z0-9]{2,8})*$", max_length=35)]
    bases: dict[BaseName, BaseName] = Field(
        default_factory=dict,
        max_length=64,
        description="English PoB base to verified local trade base.",
    )


def _web_numbers(value):
    if isinstance(value, dict):
        return {key: _web_numbers(val) for key, val in value.items()}
    if isinstance(value, list):
        return [_web_numbers(val) for val in value]
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return value


def _url(language, league, query):
    raw = json.dumps(query, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()
    gz = gzip.compress(raw, compresslevel=6, mtime=0)
    # Match the browser's gzip OS byte and unpadded base64url path segment.
    block = base64.urlsafe_b64encode(gz[:9] + b"\x0a" + gz[10:]).decode("ascii").rstrip("=")
    return f"https://{_HOSTS[language]}/trade2/search/poe2/{quote(league, safe='')}/{block}"


def trade_urls(league, query, link_locale: TradeLocale | None = None):
    """Encode the inner query. Keep English filters intact even when offering a translation."""
    if not league or league in {".", ".."} or re.search(r"[/\\\x00-\x1f]", league):
        raise ValueError("Invalid trade league.")
    if "query" in query or "status" not in query or "stats" not in query:
        raise ValueError("Expected the inner trade query.")
    order = ("status", "name", "type", "stats", "filters")
    ordered = {k: query[k] for k in order if k in query}
    ordered.update(query)
    data = _web_numbers(ordered)
    links = {"tradeUrl": _url("en", league, data)}
    if link_locale is None:
        return links
    language = link_locale.language.lower().replace("_", "-").split("-")[0]
    if (
        language == "en"
        or language not in _HOSTS
        or data.keys() - {"status", "type", "stats", "filters"}
    ):
        return links
    # The site resolves a base by localized text. Never drop or approximate this filter.
    if "type" in data:
        base = data["type"]
        if not isinstance(base, str) or base not in link_locale.bases:
            return links
        data = dict(data, type=link_locale.bases[base])
    links["localizedTradeUrl"] = _url(language, league, data)
    return links


def offer_urls(league, item, selector, link_locale: TradeLocale | None = None):
    """Match the cached offer on the trade site without a new request or seller data."""
    filters = {}
    if level := selector.get("itemLevel"):
        filters["type_filters"] = {"filters": {"ilvl": {"min": level, "max": level}}}
    if len(selector["filters"]) < 3:
        price = {"option": item["currency"], "min": item["price"], "max": item["price"]}
        filters["trade_filters"] = {"filters": {"price": price}}
    query = {
        "status": {"option": "securable"},
        "filters": filters,
        "stats": [{"type": "and", "filters": selector["filters"]}],
    }
    if selector.get("base"):
        query["type"] = selector["base"]
    return trade_urls(league, query, link_locale)
