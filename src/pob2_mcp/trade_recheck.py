"""Recheck up to three ranked packages through the installed Trader, without buying anything."""

import asyncio
import json
import time
from collections import defaultdict
from decimal import Decimal
from typing import Annotated, Any, Literal

from mcp.types import ToolAnnotations
from pydantic import Field, StrictBool, TypeAdapter, ValidationError, model_validator

from .character import match_live_character
from .files import atomic, sha
from .filters import Bounds, SlotFilter, Stat
from .market import CURRENCIES, DEFAULT_PAGES, encode
from .models import Digest, Index, Name, Operation, Token
from .profiles import Overrides, Profile
from .purchases import Price
from .trade_cache import _invalid, _read, _receipt, _summary
from .trade_links import BaseName, TradeLocale, trade_urls
from .trade_optimizer import Budget, Listing, Run

Currency = Literal["div", "ex", "c"]
Pages = Annotated[int, Field(ge=1, le=10)]
Wait = Annotated[int, Field(ge=0, le=45)]
Age = Annotated[int, Field(ge=1, le=300)]
Runs = Annotated[list[Run], Field(min_length=1, max_length=6)]


class Ref(Operation):
    """The original source slot, even if the optimizer moved a jewel."""

    run_id: Run
    slot: Name
    key: Listing


class Package(Operation):
    offers: Annotated[list[Ref], Field(min_length=1, max_length=4)]
    extra_cost: Price = 0

    @model_validator(mode="after")
    def unique(self):
        if len({r.key for r in self.offers}) != len(self.offers):
            raise ValueError("A package cannot use the same physical listing twice.")
        return self


Packages = Annotated[list[Package], Field(min_length=1, max_length=3)]


class _Rolls(Operation):
    """Server-built base, item level and exact native trade modifiers."""

    base: BaseName
    level: Index | None = None
    stats: dict[Stat, Bounds] = Field(min_length=1, max_length=6)

    def query(self, currency, budget):
        filters = {"trade_filters": {"filters": {"price": {"option": currency, "max": budget}}}}
        if self.level:
            filters["type_filters"] = {"filters": {"ilvl": {"min": self.level, "max": self.level}}}
        mods = [{"id": k, "value": v.model_dump(exclude_none=True)} for k, v in self.stats.items()]
        return {
            "status": {"option": "securable"},
            "type": self.base,
            "filters": filters,
            "stats": [{"type": "and", "filters": mods}],
        }


class _Params(Operation):
    report: dict | None = None
    skill: Name | None = None
    group: Index | None = None
    noBanner: bool = False
    profile: Profile | None = None
    overrides: Overrides | None = None


def _fallback(job):
    # Rebuild through the original typed schema. Never forward a cached body verbatim.
    if not job.get("custom"):
        return None
    q = json.loads(job["body"])["query"]
    filters = q["filters"]
    return SlotFilter(
        category=filters["type_filters"]["filters"]["category"]["option"],
        base=q.get("type"),
        pdps=filters.get("equipment_filters", {}).get("filters", {}).get("pdps"),
        stats={m["id"]: m["value"] for m in q["stats"][0]["filters"]},
    )


def _refs(packages):
    refs = dict.fromkeys((o.run_id, o.slot, o.key) for p in packages for o in p.offers)
    if len(refs) > 11 or len({r[0] for r in refs}) > 6:
        raise ValueError("Choose at most 11 distinct offers from up to 6 searches.")
    return list(refs)


def _records(market, runs, token, character, currency, budget, *, league=None, allow_stale=False):
    TypeAdapter(Runs).validate_python(runs)
    if len(set(runs)) != len(runs):
        raise ValueError("Use distinct receipts.")
    if character and not market.allow_character:
        raise ValueError("Character cache access requires --character.")
    now = int(time.time())
    records = {}
    for run in runs:
        plan, groups = _receipt(market.store, run)
        if league is None:
            league = plan.league
        if plan.league != league or plan.currency != currency:
            raise ValueError("Use the same league and currency throughout.")
        if plan.character_sha256 and not market.allow_character:
            raise ValueError("Character cache access requires --character.")
        stale = plan.token != token or plan.character_sha256 != character
        if stale and not allow_stale:
            raise ValueError("Source revision changed. Use allow_stale for an archive replay only.")
        summary = _summary(run, plan, groups, budget, stale, now)
        records[run] = (plan, groups, summary)
    return records


def _original(refs, records):
    items = {}
    versions = {}
    for run, slot, key in refs:
        plan, groups, _ = records[run]
        matches = [
            (r, g.receivedAt) for g in groups if g.slot == slot for r in g.rows if r.get("key") == key
        ]
        if len(matches) != 1 or _invalid(matches[0][0], plan):
            raise ValueError("Choose an unambiguous original offer from its actual run and slot.")
        row, stamp = matches[0]
        if versions.setdefault(key, (row["price"], row["raw"])) != (row["price"], row["raw"]):
            raise ValueError("Conflicting original listing identities or prices.")
        items[run, slot, key] = {"raw": row["raw"], "price": row["price"], "receivedAt": stamp}
    return items


def _drafts(market, snapshot, items, records, budget, currency, character, pages, locale):
    source = market.source(snapshot["hero"], character)
    swaps = [[{"slot": slot, "raw": item["raw"]}] for (_, slot, _), item in items.items()]
    trials = market.evaluate(source, swaps=swaps, metrics=["Life"])["trials"]
    # One native request per distinct selector. A batch cannot have duplicate slots.
    grouped, links = {}, {}
    seen = set()
    for (run, slot, key), trial in zip(items, trials, strict=True):
        if run not in grouped:
            raw = _read(market.store / "runs" / run / "plan.json", 1024 * 1024)
            if sha(raw)[:24] != run:
                raise ValueError("Changed original trade plan.")
            grouped[run] = (json.loads(raw), [])
        original, batches = grouped[run]
        index = next(i for i, j in enumerate(original["jobs"]) if j["slot"] == slot)
        job = original["inputs"][index]
        selector = (trial.get("selectors") or [{}])[0]
        # A weapon can have implicit, crafted and fractured stats that the
        # site does not index in the same form. Replay the typed source once
        # per slot instead. The identity AND the complete rolls still have to match.
        pure_explicit = all(s["id"].startswith("explicit.") for s in selector.get("filters") or [])
        if selector.get("base") and selector.get("filters") and pure_explicit:
            filt = _Rolls(
                base=selector["base"],
                level=selector.get("itemLevel") or None,
                stats={s["id"]: s["value"] for s in selector["filters"]},
            )
        else:
            filt = _fallback(original["jobs"][index])
        if isinstance(filt, _Rolls):
            language = locale or records[run][0].link_locale
            links[key] = (filt.model_dump(), language.model_dump() if language else None)
        fingerprint = (run, slot, encode(filt.model_dump()) if filt else None)
        if fingerprint in seen:
            continue
        seen.add(fingerprint)
        batch = next(
            (x for x in batches if x["custom"] == (filt is not None) and slot not in x["slots"]), None
        )
        if batch is None:
            batch = {"custom": filt is not None, "slots": {}}
            batches.append(batch)
        batch["slots"][slot] = (job, filt)
    if sum(len(v[1]) for v in grouped.values()) > 6:
        raise ValueError("Choose fewer finalists. A check may prepare at most six native batches.")
    ids = []
    preview = []
    for run, (original, batches) in grouped.items():
        plan = records[run][0]
        params = _Params.model_validate(original["params"])
        bound = {}
        if params.report is not None:
            from .analysis import ReportBuild

            identity = (
                {"source": "character", "sha256": character}
                if character
                else {"source": "live", "token": snapshot["hero"]["token"]}
            )
            bound = {
                "report_build": ReportBuild(**identity, **params.report),
                "expected_context": original.get("contextId"),
            }
        for batch in batches:
            slots = batch["slots"]
            filters = {k: v[1] for k, v in slots.items()} if batch["custom"] else None
            draft = market.prepare(
                snapshot,
                [row[0] for row in slots.values()],
                currency,
                budget,
                group=params.group,
                skill=params.skill,
                no_banner=params.noBanner,
                character_sha256=character,
                rules=plan.rules,
                filters=filters,
                pages=pages,
                profile=params.profile,
                overrides=params.overrides,
                link_locale=locale or plan.link_locale,
                **bound,
            )
            ids.append(draft["plan_id"])
            for query in draft["queries"].values():
                slot = query["slot"]
                preview.append(
                    dict(
                        slot=slot,
                        mode="exact_filters"
                        if isinstance(slots[slot][1], _Rolls)
                        else "original_search",
                        **{k: query[k] for k in ("tradeUrl", "localizedTradeUrl") if k in query},
                    )
                )
    return ids, preview, links


def _same(market, token, character, league=None):
    snapshot = market.snapshot()
    hero = snapshot["hero"]
    if hero.get("token") != token or (league and hero.get("lastLeague") != league):
        raise ValueError("The live hero changed. Refresh the optimizer before rechecking.")
    if character:
        if not market.allow_character:
            raise ValueError("Character cache access requires --character.")
        match_live_character(market.runtime, character, hero)
    return snapshot


def _directory(market):
    folder = market.store / "rechecks"
    if any(p.is_symlink() or p.is_junction() for p in (market.store, folder, market.store / "plans")):
        raise ValueError("Linked check directories are unsupported.")
    return folder


def _execute(market, meta, submit, wait_seconds):
    deadline = time.monotonic() + wait_seconds
    states = []
    runs = []
    sent = False
    for digest in meta["plans"]:
        run = digest[:24]
        h = _same(market, meta["token"], meta["character"], meta["league"])["hero"]
        path = market.store / "runs" / run
        if any(f.is_symlink() or f.is_junction() for f in (path.parent, path)):
            raise ValueError("Linked receipts are unsupported.")
        if not path.exists():
            if not submit or (sent and time.monotonic() >= deadline):
                states.append({"run_id": run, "state": "needs_submit"})
                break
            # Market.start writes its receipt before the bridge call. A timeout is not retried.
            try:
                ack = market.start(digest)
            except FileExistsError:
                ack = {"state": "check_run"}
            sent |= bool(ack.get("submitted"))
            if ack["state"] not in {"pending", "complete", "check_run"}:
                states.append(
                    {
                        "run_id": run,
                        "state": "rejected" if ack["state"] == "rejected" else "unconfirmed",
                    }
                )
                break
        if sha(_read(path / "plan.json", 1024 * 1024)) != digest:
            raise ValueError("Trade recheck plan receipt changed.")
        collect = h.get("tradeRun") == run and h.get("trade") == "review_previous_run"
        if (path / "results.json").exists() and not collect:
            state = "complete"
        else:
            try:
                _, response, _ = market.read(run, wait=max(0, deadline - time.monotonic()))
            except (OSError, ValueError, RuntimeError, TimeoutError):
                state = "unconfirmed"
            else:
                state = (
                    response["state"]
                    if response["state"] in {"complete", "pending", "failed"}
                    else "unconfirmed"
                )
        states.append({"run_id": run, "state": state})
        if state != "complete":
            break
        runs.append(run)
    return states, runs, sent


def _compare(packages, items, records, budget, max_age, replay):
    matching = defaultdict(list)
    versions = defaultdict(set)
    invalid = set()
    wanted = {k for _, _, k in items}
    for run, (plan, groups, _) in records.items():
        for group in groups:
            for row in group.rows:
                key = row.get("key")
                if not isinstance(key, str) or key not in wanted:
                    continue
                if _invalid(row, plan):
                    invalid.add(key)
                    continue
                versions[key].add((row["raw"], row["price"]))
                matching[group.slot, key].append((group.receivedAt, run, row))
    now = int(time.time())
    rows = []
    for rank, pkg in enumerate(packages, 1):
        extra = Decimal(str(pkg.extra_cost))
        old_cost = extra
        current = extra
        found = True
        partial = []
        receipts = []
        for ref in pkg.offers:
            item = items[ref.run_id, ref.slot, ref.key]
            old_cost += Decimal(str(item["price"]))
            result = {
                "key": ref.key,
                "slot": ref.slot,
                "original_run_id": ref.run_id,
                "originalPrice": item["price"],
                "originalReceivedAt": item["receivedAt"],
            }
            matches = matching.get((ref.slot, ref.key))
            if ref.key in invalid:
                status = "invalid_listing"
            elif len(versions[ref.key]) > 1:
                status = "conflicting_listing"
            elif not matches:
                status = "not_returned"
            else:
                at, run, new = max(matches, key=lambda row: row[0])
                age = max(0, now - at)
                result.update(run_id=run, receivedAt=at, ageSeconds=age)
                if new["raw"] != item["raw"]:
                    status = "item_changed"
                elif not replay and (at < item["receivedAt"] or at > now or age > max_age):
                    status = "aged"
                else:
                    diff = Decimal(str(new["price"])) - Decimal(str(item["price"]))
                    status = "same" if diff == 0 else "repriced"
                    current += Decimal(str(new["price"]))
                    result.update(price=new["price"], priceDelta=float(diff))
                    receipts.append(run)
            found &= status in ("same", "repriced")
            partial.append(dict(result, status=status))
        within = found and current <= Decimal(str(budget))
        row = {
            "rank": rank,
            "offers": partial,
            "extra_cost": pkg.extra_cost,
            "originalCost": float(old_cost),
            "cost": float(current) if found else None,
            "withinBudget": within if found else None,
            "left": float(Decimal(str(budget)) - current) if found else None,
            "availabilityVerified": found and not replay,
            "run_ids": list(dict.fromkeys(receipts)),
        }
        rows.append(row)
    return rows


def recheck(
    market,
    *,
    packages=None,
    budget=None,
    currency=None,
    token=None,
    character_sha256=None,
    check_id=None,
    submit=False,
    wait_seconds=20,
    pages=DEFAULT_PAGES,
    allow_stale=False,
    replay_run_ids=None,
    max_age_seconds=120,
    link_locale=None,
):
    if submit and (not check_id or not token or replay_run_ids):
        raise ValueError("Submit a prepared check_id with the latest token. Never submit an archive.")
    if check_id:
        if (
            packages is not None
            or any(x is not None for x in (budget, currency, character_sha256, link_locale))
            or allow_stale
        ):
            raise ValueError(
                "Do not change a prepared recheck. Supply check_id and optional token only."
            )
        TypeAdapter(Digest).validate_python(check_id)
        raw = _read(_directory(market) / (check_id + ".json"), 1024 * 1024)
        if sha(raw) != check_id:
            raise ValueError("Recheck receipt changed.")
        meta = json.loads(raw)
        if token is not None and token != meta["token"]:
            raise ValueError("Prepared check belongs to a different token.")
        token = meta["token"]
        budget, currency, character_sha256, pages = (
            meta["budget"],
            meta["currency"],
            meta["character"],
            meta["pages"],
        )
        packages = [Package.model_validate(x) for x in meta["packages"]]
        allow_stale = meta["archive"]
    elif not all((packages, budget, currency, token)):
        raise ValueError("Prepare with token, packages, currency and budget.")
    refs = _refs(packages)
    original = _records(
        market,
        list(dict.fromkeys(r for r, _, _ in refs)),
        token,
        character_sha256,
        currency,
        budget,
        allow_stale=allow_stale,
    )
    items = _original(refs, original)
    league = next(iter(original.values()))[0].league
    stale = any(data[2]["stale"] for data in original.values())
    response = {
        "submitted": False,
        "currency": currency,
        "budget": budget,
        "league": league,
        "pages": pages,
        "staleSource": stale,
        "availabilityVerified": False,
        "originalAgeSeconds": max(0, int(time.time()) - min(x["receivedAt"] for x in items.values())),
        "warnings": [
            "An absent listing is not proof of sale. Checks do not reserve items.",
            "Exact matches require the same Trader key and item text. Setup costs are supplied.",
        ],
    }
    fingerprint = sha(encode(list(items.values())))
    if check_id and meta["fingerprint"] != fingerprint:
        raise ValueError("Original result changed. Prepare another check.")
    if replay_run_ids:
        fresh = _records(
            market,
            replay_run_ids,
            token,
            character_sha256,
            currency,
            budget,
            league=league,
            allow_stale=allow_stale,
        )
        return dict(
            response,
            state="replay_only",
            run_ids=[],
            replayedRunIds=replay_run_ids,
            selection=None,
            coverage=[rec[2] for rec in fresh.values()],
            rows=_compare(packages, items, fresh, budget, max_age_seconds, True),
        )
    snapshot = _same(market, token, character_sha256, league)
    if not check_id:
        folder = _directory(market)
        try:
            plans, preview, links = (
                ([], [], {})
                if stale
                else _drafts(
                    market,
                    snapshot,
                    items,
                    original,
                    budget,
                    currency,
                    character_sha256,
                    pages,
                    link_locale,
                )
            )
        except (KeyError, AttributeError, TypeError, IndexError, ValidationError, json.JSONDecodeError):
            raise ValueError(
                "Invalid source search or PoB selector. Prepare the original search again."
            ) from None
        _same(market, token, character_sha256, league)
        meta = {
            "token": token,
            "character": character_sha256,
            "league": league,
            "currency": currency,
            "budget": budget,
            "packages": [p.model_dump() for p in packages],
            "pages": pages,
            "plans": plans,
            "links": links,
            "archive": stale,
            "fingerprint": fingerprint,
        }
        raw = encode(meta)
        check_id = sha(raw)
        atomic(folder / (check_id + ".json"), raw)
        return dict(
            response,
            check_id=check_id,
            state="replay_only" if stale else "prepared",
            batches=len(plans),
            queries=preview,
            run_ids=[],
            rows=_compare(packages, items, original, budget, max_age_seconds, True),
        )
    if stale or meta["archive"]:
        raise ValueError("This check is for archive replay only. Supply replay_run_ids.")
    states, runs, sent = _execute(market, meta, submit, wait_seconds)
    _same(market, token, character_sha256, league)
    if len(runs) != len(meta["plans"]):
        return dict(
            response | {"submitted": sent},
            check_id=check_id,
            state=states[-1]["state"],
            batches=states,
            run_ids=runs,
            selection=None,
            rows=[],
        )
    fresh = _records(market, runs, token, character_sha256, currency, budget, league=league)
    rows = _compare(packages, items, fresh, budget, max_age_seconds, False)
    for package in rows:
        for offer in package["offers"]:
            if "price" in offer and offer["key"] in meta["links"]:
                filt, language = meta["links"][offer["key"]]
                locale = TradeLocale.model_validate(language) if language else None
                query = _Rolls.model_validate(filt).query(CURRENCIES[currency], offer["price"])
                query["filters"]["trade_filters"]["filters"]["price"]["min"] = offer["price"]
                offer.update(trade_urls(league, query, locale))
    chosen = next((x["rank"] for x in rows if x["availabilityVerified"] and x["withinBudget"]), None)
    return dict(
        response | {"submitted": sent, "availabilityVerified": chosen is not None},
        state="complete",
        check_id=check_id,
        run_ids=runs,
        batches=states,
        coverage=[rec[2] for rec in fresh.values()],
        maxAgeSeconds=max_age_seconds,
        selection=chosen,
        rows=rows,
    )


def register_trade_recheck(server, market):
    @server.tool(
        annotations=ToolAnnotations(
            readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=True
        )
    )
    async def pob_trade_recheck(
        packages: Packages | None = None,
        budget: Budget | None = None,
        currency: Currency | None = None,
        token: Token | None = None,
        character_sha256: Digest | None = None,
        check_id: Digest | None = None,
        submit: StrictBool = False,
        wait_seconds: Wait = 20,
        pages: Pages = DEFAULT_PAGES,
        allow_stale: StrictBool = False,
        replay_run_ids: Runs | None = None,
        max_age_seconds: Age = 120,
        link_locale: TradeLocale | None = None,
    ) -> dict[str, Any]:
        """Prepare exact Trader checks for the winner and up to two alternatives in priority order.
        Use offers with run_id, original slot and key. extra_cost includes all non-listing costs.
        Only after an explicit market request and budget, send check_id, token and submit=true.
        On pending, poll the same check_id only. needs_submit allows the next unsent batch.
        Check selection, package availability, ages and repriced totals. No reservation or purchase.
        Archive comparison via replay_run_ids never submits or verifies current availability.
        """
        return await asyncio.to_thread(
            recheck,
            market,
            packages=packages,
            budget=budget,
            currency=currency,
            token=token,
            character_sha256=character_sha256,
            check_id=check_id,
            submit=submit,
            wait_seconds=wait_seconds,
            pages=pages,
            allow_stale=allow_stale,
            replay_run_ids=replay_run_ids,
            max_age_seconds=max_age_seconds,
            link_locale=link_locale,
        )
