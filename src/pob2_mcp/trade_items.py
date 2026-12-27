"""Standalone listings via PoB Trader. No character, equipment or stat simulation."""

import asyncio
import json
import re
import time
from copy import deepcopy
from typing import Annotated, Any, Literal

from mcp.types import ToolAnnotations
from pydantic import Field

from .files import atomic, sha
from .item_filters import ItemFilters
from .market import CURRENCIES, Market, encode
from .models import Digest
from .trade_links import TradeLocale, trade_urls

League = Annotated[str, Field(min_length=1, max_length=128)]
Wait = Annotated[int, Field(ge=0, le=45)]
Run = Annotated[str, Field(pattern="^[a-f0-9]{24}$")]
_USES = re.compile(r"\b(\d+)\s+uses?\s+remaining\b|\buses? remaining:\s*(\d+)", re.IGNORECASE)
_PSEUDO = "pseudo.pseudo_number_of_uses_remaining"


def prepare_items(market: Market, league, filters, currency, budget, pages=2, link_locale=None):
    if not re.fullmatch(r"[\w ()'.,+-]{1,128}", league) or league.strip() != league:
        raise ValueError("Provide the plain league name from the trade site.")
    if type(pages) is not int or not 1 <= pages <= 10 or currency not in CURRENCIES:
        raise ValueError("Choose 1 to 10 pages and a supported price currency.")
    query = filters.query(CURRENCIES[currency], budget)
    links = trade_urls(league, query, link_locale)
    body = encode({"query": query, "sort": {"price": "asc"}})
    if len(body) > 32000:
        raise ValueError("Item query exceeds the bridge limit.")
    params = {"league": league, "budget": budget, "currency": currency, "pages": pages}
    plan = dict(
        params,
        kind="items",
        jobs=[{"body": body.decode()}],
        link_locale=link_locale.model_dump() if link_locale else None,
        created=time.time_ns(),
    )
    raw = encode(plan)
    key = sha(raw)
    atomic(market.store / "plans" / (key + ".json"), raw)
    return dict(params, **links, query=query, submitted=False, plan_id=key, maxItems=pages * 10)


def listing_links(league, query, row, uses, locale):
    """Narrow a search to this price, level and remaining uses without seller identifiers."""
    q = deepcopy(query)
    filters = q["filters"]
    price = filters["trade_filters"]["filters"]["price"]
    price["min"] = price["max"] = row["price"]
    if level := row.get("ilvl"):
        types = filters.setdefault("type_filters", {"filters": {}})["filters"]
        types["ilvl"] = {"min": level, "max": level}
    if uses:
        mods = q["stats"][0]["filters"]
        stat = next((m for m in mods if m["id"] == _PSEUDO), None)
        if stat:
            stat["value"] = {"min": uses, "max": uses}
        elif len(mods) < 30:
            mods.append({"id": _PSEUDO, "value": {"min": uses, "max": uses}})
    return trade_urls(league, q, locale)


def review_items(market: Market, run_id, top=10, sort_by="price", wait_seconds=0):
    plan, data, _ = market.read(run_id, wait_seconds, items=True)
    query = json.loads(plan["jobs"][0]["body"])["query"]
    locale = TradeLocale.model_validate(plan["link_locale"]) if plan.get("link_locale") else None
    league = plan["league"]
    info = {
        "run_id": run_id,
        "state": data["state"],
        "league": league,
        "currency": plan["currency"],
        "budget": plan["budget"],
        "maxItems": plan["pages"] * 10,
        **trade_urls(league, query, locale),
    }
    if data["state"] != "complete":
        return dict(info, reason=data.get("reason"))
    bounds = next((m["value"] for m in query["stats"][0]["filters"] if m["id"] == _PSEUDO), {})
    offers, seen = [], set()
    received = rejected = 0
    for group in data["results"]:
        for row in group["rows"]:
            received += 1
            price = row["price"]
            if (
                row["currency"] != CURRENCIES[plan["currency"]]
                or not 0 < price <= plan["budget"]
                or row["key"] in seen
            ):
                rejected += 1
                continue
            match = _USES.search(row["raw"])
            uses = int(match[1] or match[2]) if match else None
            if bounds and (
                not uses or not bounds.get("min", 0) <= uses <= bounds.get("max", float("inf"))
            ):
                rejected += 1
                continue
            seen.add(row["key"])
            offer = {
                k: row[k]
                for k in ("key", "price", "currency", "name", "base", "rarity", "ilvl", "raw")
                if k in row
            }
            offer.update(usesRemaining=uses, pricePerUse=price / uses if uses else None)
            offers.append(offer)
    if sort_by == "price_per_use":
        offers.sort(key=lambda o: (o["pricePerUse"] or float("inf"), o["price"]))
    else:
        offers.sort(key=lambda o: o["price"])
    for row in offers[:top]:
        row.update(listing_links(league, query, row, row["usesRemaining"], locale))
    return dict(
        info,
        received=received,
        rejected=rejected,
        matched=len(offers),
        sortBy=sort_by,
        offers=offers[:top],
        tradeUrlKind="filtered_search",
        note="Prices are per listing. Per-use ranking covers fetched offers only. Verify rolls on trade.",
    )


def register_trade_items(server, market, read):
    @server.tool(annotations=read)
    async def pob_trade_items(
        league: League,
        filters: ItemFilters,
        currency: Literal["div", "ex", "c"],
        budget: Annotated[float, Field(gt=0, le=1e9, allow_inf_nan=False)],
        pages: Annotated[int, Field(ge=1, le=10)] = 2,
        link_locale: TradeLocale | None = None,
    ) -> dict[str, Any]:
        """Prepare a price-sorted search for any listed item, including tablets and waystones.
        No build, slot, simulation or market request. Use English base/name and numeric trade IDs.
        Budget is per listing. Each page covers up to ten results. Check the league and query first.
        """
        return await asyncio.to_thread(
            prepare_items, market, league, filters, currency, budget, pages, link_locale
        )

    @server.tool(
        annotations=ToolAnnotations(
            readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=True
        )
    )
    async def pob_trade_items_search(plan_id: Digest, wait_seconds: Wait = 20) -> dict[str, Any]:
        """Submit a standalone plan once via authenticated PoB, only on explicit request within budget.
        If pending or unconfirmed, use pob_trade_items_review with run_id. Never resubmit.
        """
        sent = await asyncio.to_thread(market.start, plan_id, items=True)
        if sent["state"] not in ("pending", "complete") or not wait_seconds:
            return sent
        try:
            return await asyncio.to_thread(
                review_items, market, sent["run_id"], wait_seconds=wait_seconds
            )
        except (RuntimeError, ValueError, OSError) as exc:
            return dict(sent, warning=str(exc))

    @server.tool(annotations=read)
    async def pob_trade_items_review(
        run_id: Run,
        top: Annotated[int, Field(ge=1, le=100)] = 10,
        sort_by: Literal["price", "price_per_use"] = "price",
        wait_seconds: Wait = 0,
    ) -> dict[str, Any]:
        """Poll or re-rank one standalone receipt without a market request.
        Missing tablet uses sort last. Links are filtered searches, not guaranteed single listings.
        """
        return await asyncio.to_thread(review_items, market, run_id, top, sort_by, wait_seconds)
