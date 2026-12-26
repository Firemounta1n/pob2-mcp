"""Read completed Trader receipts without polling, collecting or submitting requests."""

import json
import math
import re
import time
from collections import Counter
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .checks import Rules
from .files import sha
from .market import CURRENCIES, LEGACY_PAGES
from .models import Digest, Token
from .trade_links import TradeLocale


class _Record(BaseModel):
    model_config = ConfigDict(strict=True)


class _Slot(_Record):
    slot: Annotated[str, Field(min_length=1, max_length=128, pattern=r"^[^\x00-\x1f]+$")]


class _Plan(_Record):
    token: Token
    character_sha256: Digest | None = None
    league: str
    budget: Annotated[float, Field(gt=0, allow_inf_nan=False)]
    currency: str
    pages: Annotated[int, Field(ge=1, le=10)] = LEGACY_PAGES
    jobs: Annotated[list[_Slot], Field(min_length=1, max_length=11)]
    inputs: Annotated[list[_Slot], Field(min_length=1, max_length=11)]
    created: Annotated[int, Field(gt=0)]
    rules: Rules | None = None
    link_locale: TradeLocale | None = None


class _Group(_Slot):
    receivedAt: Annotated[int, Field(gt=0)]
    rows: Annotated[list[dict], Field(max_length=100)]


class _Results(_Record):
    run_id: str
    state: str
    results: Annotated[list[_Group], Field(max_length=11)]


def _read(path, limit):
    if path.is_symlink() or path.is_junction() or not path.is_file():
        raise ValueError("Missing or linked trade cache. Finish pob_trade_review first.")
    with path.open("rb") as stream:
        raw = stream.read(limit + 1)
    if len(raw) > limit:
        raise ValueError("Trade cache exceeds its size limit.")
    return raw


def _receipt(store, run):
    folder = store / "runs" / run
    for path in (store, folder.parent, folder):
        if path.is_symlink() or path.is_junction():
            raise ValueError("Linked trade cache directories are unsupported.")
    raw = _read(folder / "plan.json", 1024 * 1024)
    if sha(raw)[:24] != run:
        raise ValueError("Trade plan digest differs from run_id.")
    try:
        plan = _Plan.model_validate(json.loads(raw))
        data = _Results.model_validate(json.loads(_read(folder / "results.json", 40 * 1024 * 1024)))
    except (ValidationError, json.JSONDecodeError, UnicodeError, RecursionError):
        raise ValueError("Invalid cached trade plan or result format.") from None
    if data.run_id != run or data.state != "complete":
        raise ValueError("Expected complete cached results for the same run_id.")
    slots = [j.slot for j in plan.jobs]
    actual = [g.slot for g in data.results]
    if (
        len(set(slots)) != len(slots)
        or [i.slot for i in plan.inputs] != slots
        or len(set(actual)) != len(actual)
        or not set(actual).issubset(slots)
        or any(len(g.rows) > plan.pages * 10 for g in data.results)
    ):
        raise ValueError("Trade result slots or page counts disagree with the original plan.")
    return plan, data.results


def _invalid(row, plan):
    if row.get("currency") != CURRENCIES[plan.currency]:
        return "wrong_currency"
    price = row.get("price")
    if type(price) not in (int, float) or not 0 < price <= plan.budget or not math.isfinite(price):
        return "invalid_price"
    key = row.get("key")
    if not isinstance(key, str) or not re.fullmatch("[0-9a-f]{40}", key):
        return "invalid_key"
    # Equip accepts at most 16,000 characters, while the bridge accepts 32 KiB.
    raw = row.get("raw")
    if (
        not isinstance(raw, str)
        or not raw.startswith("Rarity: ")
        or len(raw) > 16000
        or len(raw.encode("utf-8", "surrogatepass")) > 32768
        or re.search(r"[\x00\ud800-\udfff]|[\r\n]Unique ID:", raw)
    ):
        return "invalid_item"
    return None


def _summary(run, plan, groups, budget, stale, now):
    created = plan.created // 10**9
    if created > now + 60 or any(not created <= g.receivedAt <= now + 60 for g in groups):
        raise ValueError("Inconsistent trade result timestamp.")
    slots = {g.slot: len(g.rows) for g in groups}
    missing = [j.slot for j in plan.jobs if j.slot not in slots]
    capped = [k for k, count in slots.items() if count == plan.pages * 10]
    oldest = min((g.receivedAt for g in groups), default=created)
    return {
        "run_id": run,
        "source": "character" if plan.character_sha256 else "live",
        "pages": plan.pages,
        "budget": plan.budget,
        "ageSeconds": max(0, now - oldest),
        "received": sum(slots.values()),
        "slots": slots,
        "missingSlots": missing,
        "cappedSlots": capped,
        "stale": stale,
        "partial": bool(missing or capped or plan.budget < budget),
        "rules": plan.rules.model_dump() if plan.rules else None,
        "link_locale": plan.link_locale.model_dump() if plan.link_locale else None,
    }


def load_runs(market, run_ids, hero, character_sha256, currency, budget, *, allow_stale=False):
    """Return unique slot/listing choices. A package must also enforce unique listing keys."""
    if (
        not 1 <= len(run_ids) <= 6
        or not all(isinstance(r, str) and re.fullmatch("[a-f0-9]{24}", r) for r in run_ids)
        or len(set(run_ids)) != len(run_ids)
    ):
        raise ValueError("Choose one to six distinct trade run IDs.")
    if (
        currency not in CURRENCIES
        or type(budget) not in (int, float)
        or not math.isfinite(budget)
        or budget <= 0
    ):
        raise ValueError("Choose a positive trade budget and one supported currency.")
    if not re.fullmatch("[a-f0-9]{32}", hero.get("token") or "") or not hero.get("lastLeague"):
        raise ValueError("Inspect the current hero and league before replaying trades.")
    if character_sha256 is not None and not re.fullmatch("[a-f0-9]{64}", character_sha256):
        raise ValueError("Invalid character revision.")
    now = int(time.time())
    items, versions, conflicts = {}, {}, set()
    excluded = Counter()
    info = {
        "runs": [],
        "received": 0,
        "stale": False,
        "partial": False,
        "warnings": ["Cached offers only. Recheck availability and prices before purchase."],
    }
    for run in run_ids:
        plan, groups = _receipt(market.store, run)
        if plan.league != hero["lastLeague"] or plan.currency != currency:
            raise ValueError("Every trade run must match the selected league and currency.")
        if (plan.character_sha256 or character_sha256) and not market.allow_character:
            raise ValueError("Character cache access requires --character.")
        stale = plan.token != hero["token"] or plan.character_sha256 != character_sha256
        if stale and not allow_stale:
            raise ValueError("Trade source or revision changed. Use allow_stale only for a replay.")
        summary = _summary(run, plan, groups, budget, stale, now)
        info["runs"].append(summary)
        info["received"] += summary["received"]
        info["stale"] |= stale
        info["partial"] |= summary["partial"]
        for g in groups:
            for row in g.rows:
                reason = _invalid(row, plan)
                if reason:
                    excluded[reason] += 1
                    continue
                key = row["key"]
                version = (row["price"], row["raw"])
                if versions.setdefault(key, version) != version:
                    conflicts.add(key)
                if row["price"] > budget:
                    excluded["over_budget"] += 1
                    continue
                identity = g.slot, key
                if identity in items:
                    excluded["duplicate"] += 1
                    if items[identity]["receivedAt"] >= g.receivedAt:
                        continue
                items[identity] = {
                    "slot": g.slot,
                    "key": key,
                    "price": row["price"],
                    "currency": row["currency"],
                    "raw": row["raw"],
                    "run_id": run,
                    "receivedAt": g.receivedAt,
                }
    if info["stale"]:
        info["warnings"].append("Replay using offers from a different source or revision.")
    if info["partial"]:
        info["warnings"].append(
            "Check missing slots, capped slots and search budgets for limited coverage."
        )
    for identity in list(items):
        if identity[1] in conflicts:
            del items[identity]
            excluded["conflicting_listing"] += 1
    if len(items) > 1100:
        raise ValueError("Choose fewer runs. At most 1,100 unique slot/listing choices.")
    info["excludedByReason"] = dict(excluded)
    return list(items.values()), info
