"""Generate and score locally. Only an explicit start can enqueue a native Trader request."""

import itertools
import json
import math
import re
import time
from collections import Counter
from decimal import Decimal

from .character import inspect_character, match_live_character
from .checks import EXTRA_STATS, Rules, violations
from .files import atomic, sha
from .trade_links import TradeLocale, offer_urls, trade_urls

DEFAULT_PAGES = 10
# Plans created before per-slot pagination always requested two pages.
LEGACY_PAGES = 2

METRICS = (
    "Life",
    "EnergyShield",
    "Evasion",
    "Armour",
    "BlockChance",
    "TotalEHP",
    "PhysicalMaximumHitTaken",
    "ChaosMaximumHitTaken",
    "FireMaximumHitTaken",
    "ColdMaximumHitTaken",
    "LightningMaximumHitTaken",
    "FireResistTotal",
    "ColdResistTotal",
    "LightningResistTotal",
    "ChaosResistTotal",
    "Str",
    "Dex",
    "Int",
    "ReqStr",
    "ReqDex",
    "ReqInt",
    "SpiritUnreserved",
    "Spirit",
    "ManaUnreserved",
    "ManaPerSecondCost",
    "CombinedDPS",
    "TotalDPS",
    "AverageDamage",
    "ShockChance",
    "CurrentShock",
    "Speed",
    "HitChance",
)
CURRENCIES = {"div": "divine", "ex": "exalted", "c": "chaos"}


def encode(data):
    return json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()


def trade_link(league, item, selector):
    """The original single-URL API always returns the English link."""
    return offer_urls(league, item, selector)["tradeUrl"]


def compact(stats, metrics=METRICS):
    return {k: stats[k] for k in metrics if k in stats}


def batch_options(groups, budget, pair=None):
    seen = set()
    limit = Decimal(str(budget))
    pools = {}
    for group in groups:
        pool = pools[group["slot"]] = []
        for row in group["rows"]:
            key = group["slot"], row["key"]
            if key in seen or not 0 < Decimal(str(row["price"])) <= limit:
                continue
            seen.add(key)
            item = dict(row, slot=group["slot"])
            pool.append(item)
            yield [item]
    if pair:
        if len(set(pair)) != 2 or set(pair) - pools.keys():
            raise ValueError("Choose two different searched slots.")
        for a, b in itertools.product(*(pools[k] for k in pair)):
            if a["key"] != b["key"] and Decimal(str(a["price"])) + Decimal(str(b["price"])) <= limit:
                yield [a, b]


def review_coverage(jobs, results, rows, pages):
    """Keep distinct slot samples separate from joint package trials."""
    slots = {job["slot"]: {"received": 0, "checked": 0, "eligible": 0} for job in jobs}
    for group in results:
        slots[group["slot"]]["received"] += len(group["rows"])
    pairs = {"checked": 0, "eligible": 0}
    for row in rows:
        offers = row["offers"]
        counts = pairs if len(offers) > 1 else slots[offers[0]["slot"]]
        counts["checked"] += 1
        if not row["flags"]:
            counts["eligible"] += 1
    return {
        "maxItemsPerSlot": pages * 10,
        "slots": slots,
        "pairs": pairs,
        "note": "The page limit is a ceiling. Eligible rows may still lose a goal. Verify finalists.",
    }


class Market:
    def __init__(self, runtime, store=None, *, allow_character=False):
        self.runtime = runtime
        self.allow_character = allow_character
        self.store = store or runtime.root / "market"

    def snapshot(self):
        data = self.runtime.live()
        hero = data["hero"]
        if not hero.get("trade"):
            raise ValueError("Install the trade-enabled bridge and restart PoB.")
        if not hero.get("lastLeague"):
            raise ValueError("The live build needs an imported league.")
        return data

    def request(self, token, mode, **args):
        return self.runtime.live(dict(mode="trade_" + mode, token=token, **args))

    def export(self, hero):
        xml = self.request(hero["token"], "export")["xml"]
        return {"xml": xml, "name": hero["build"]}

    def evaluate(self, source, **kwargs):
        report = kwargs.pop("report", None)
        if report is None:
            request = dict(source, market=kwargs)
        else:
            # Only pass validated selection fields into the same detached flow as optimizers.
            from .analysis import ReportBuild
            from .optimization import SOURCE_FIELDS

            if not isinstance(report, dict) or SOURCE_FIELDS.intersection(report):
                raise ValueError("Invalid cached selection.")
            selection = ReportBuild(source="saved", name="Selection", **report)
            opts = selection.model_dump(exclude=SOURCE_FIELDS, exclude_none=True)
            request = dict(source, analysis={**kwargs, **opts, "modeName": "trade_screen"})
        result = self.runtime.worker(request)
        if "error" in result:
            raise ValueError(result["error"])
        return result

    def source(self, hero, character_sha256=None):
        if not character_sha256:
            return self.export(hero)
        if not self.allow_character:
            raise ValueError("Character cache access requires --character.")
        match_live_character(self.runtime, character_sha256, hero)
        return inspect_character(self.runtime, character_sha256, export=True)

    def prepare(
        self,
        snapshot,
        jobs,
        currency,
        budget,
        *,
        skill=None,
        group=None,
        no_banner=False,
        context=None,
        character_sha256=None,
        rules=None,
        filters=None,
        pages=DEFAULT_PAGES,
        profile=None,
        overrides=None,
        link_locale: TradeLocale | None = None,
        report_build=None,
        expected_context=None,
    ):
        h = snapshot["hero"]
        if report_build is not None:
            if report_build.source == "saved":
                raise ValueError("Saved XML cannot anchor trade. Keep the saved analysis offline.")
            if report_build.source == "live" and report_build.token != h.get("token"):
                raise ValueError("Different open hero or revision. Refresh pob_context.")
            if not expected_context:
                raise ValueError("A matching context_id from pob_context is required.")
            character_sha256 = report_build.sha256
            skill, group = report_build.skill, report_build.group
            profile, overrides = report_build.profile, report_build.overrides
        if type(pages) is not int or not 1 <= pages <= 10:
            raise ValueError("Choose 1 to 10 pages per slot.")
        if pages != LEGACY_PAGES and h.get("maxTradePages", 0) < pages:
            raise ValueError("Update the trade bridge and restart PoB for configurable pages.")
        if not 1 <= len(jobs) <= 11 or len({j["slot"] for j in jobs}) != len(jobs):
            raise ValueError("Specify 1 to 11 unique equipped slots.")
        if currency not in CURRENCIES or not math.isfinite(budget) or budget <= 0:
            raise ValueError("Provide a positive budget and currency.")
        for job in jobs:
            if (
                not job["weights"]
                or len(job["weights"]) > 8
                or any(
                    not 0 < w["weightMult"] <= 1000
                    or not re.fullmatch(r"[A-Za-z0-9_]{1,64}", w["stat"])
                    for w in job["weights"]
                )
            ):
                raise ValueError("Use one to eight positive stat weights.")
        if character_sha256 and not (skill or group):
            raise ValueError("Choose a skill or group from pob_character.")
        source = self.source(h, character_sha256)
        params = {"skill": skill, "group": group, "noBanner": no_banner}
        if report_build is not None:
            from .context import context_id
            from .optimization import SOURCE_FIELDS

            rules = rules or Rules()
            if context_id(report_build, sha(source["xml"].encode()), rules) != expected_context:
                raise ValueError("Context or exported hero changed. Refresh pob_context.")
            params["report"] = report_build.model_dump(exclude=SOURCE_FIELDS, exclude_none=True)
        if profile:
            params.update(profile=profile, overrides=overrides)
        if filters is None:
            result = self.evaluate(
                source, jobs=jobs, limit=budget, currency=CURRENCIES[currency], **params
            )
        else:
            result = self.evaluate(source, slots=list(filters), **params)
            for job in jobs:
                for w in job["weights"]:
                    value = result["base"].get(w["stat"])
                    if type(value) not in (int, float) or value <= 0:
                        raise ValueError("Each ranking metric needs a positive numeric baseline.")
            result["queries"] = [
                {
                    "query": filters[job["slot"]].query(CURRENCIES[currency], budget),
                    "weights": job["weights"],
                    "tested": 0,
                }
                for job in jobs
            ]
        summaries = {}
        payload = []
        for job, row in zip(jobs, result["queries"], strict=True):
            query = row["query"]
            price = query["filters"]["trade_filters"]["filters"]["price"]
            if (
                not row["weights"]
                or query["status"]["option"] != "securable"
                or price.get("max") != budget
                or price.get("option") != CURRENCIES[currency]
            ):
                raise ValueError("Native query failed budget or weight checks.")
            if job.get("pdps"):
                query["filters"]["equipment_filters"] = {"filters": {"pdps": {"min": job["pdps"]}}}
                if len(row["weights"]) >= 31:
                    query["stats"][0]["filters"].pop()
                    row["weights"].pop()
            sort = {"price": "asc"} if filters is not None else {"statgroup.0": "desc"}
            body = encode({"query": query, "sort": sort}).decode()
            payload.append({"slot": job["slot"], "body": body, "custom": filters is not None})
            summaries[job.get("name", job["slot"])] = {
                "slot": job["slot"],
                **trade_urls(h["lastLeague"], query, link_locale),
                "weights": row["weights"],
                "required": job.get("required", []),
                "tested": row["tested"],
                "metric": job["weights"][0]["stat"],
                "baseline": compact(result["base"], [w["stat"] for w in job["weights"]]),
            }
            if filters is not None:
                summaries[job["slot"]]["query"] = query
        if any(len(j["body"].encode()) > 32000 for j in payload) or len(encode(payload)) > 125000:
            raise ValueError("Queries exceed the bridge limit. Use fewer filters or slots.")
        plan = {
            "contextId": expected_context,
            "character_sha256": character_sha256,
            "pages": pages,
            "rules": rules.model_dump() if rules is not None else None,
            "token": h["token"],
            "league": h["lastLeague"],
            "budget": budget,
            "currency": currency,
            "jobs": payload,
            "inputs": jobs,
            "params": params,
            "context": context or {},
            "created": time.time_ns(),
        }
        if link_locale is not None:
            plan["link_locale"] = link_locale.model_dump()
        raw = encode(plan)
        key = sha(raw)
        atomic(self.store / "plans" / (key + ".json"), raw)
        return {
            "plan_id": key,
            "contextId": expected_context,
            "selection": result.get("selection"),
            "submitted": False,
            "pages": pages,
            "maxItemsPerSlot": pages * 10,
            "source": "character" if character_sha256 else "live",
            "character_sha256": character_sha256,
            "baselineFlags": violations(result["base"], rules),
            "league": plan["league"],
            "budget": budget,
            "currency": currency,
            "queries": summaries,
            "hero": result["hero"],
            "base": compact(
                result["base"], {*METRICS, *(w["stat"] for j in jobs for w in j["weights"])}
            ),
        }

    def item_status(self):
        state = self.runtime.live({"mode": "trade_items_status"})
        if not state.get("trade"):
            raise ValueError("Update the trade bridge and restart PoB for standalone item searches.")
        return state

    def standalone_status(self):
        state = self.item_status()
        info = {"itemTrade": state["trade"]}
        if state["trade"] in ("busy", "review_previous_run"):
            # A local receipt is a hint, not proof the in-flight task is this search.
            receipt = self.store / "last.json"
            if receipt.is_file():
                last = json.loads(receipt.read_bytes())
                if last.get("source") == "items":
                    info["lastItemRun"] = last.get("run_id")
        return info

    def start(self, plan_id, *, expected_context=None, items=False):
        if not re.fullmatch("[a-f0-9]{64}", plan_id):
            raise ValueError("Invalid plan ID.")
        raw = (self.store / "plans" / (plan_id + ".json")).read_bytes()
        if sha(raw) != plan_id:
            raise ValueError("Plan changed. Generate a new plan.")
        plan = json.loads(raw)
        if (plan.get("kind") == "items") != items:
            raise ValueError("Wrong trade workflow for this plan.")
        if expected_context is not None and plan.get("contextId") != expected_context:
            raise ValueError("Plan belongs to another context. Prepare a new bound plan.")
        run = plan_id[:24]
        directory = self.store / "runs" / run
        result = {
            "run_id": run,
            "source": "items" if items else "character" if plan.get("character_sha256") else "live",
            "pages": plan.get("pages", LEGACY_PAGES),
            "state": "queued",
            "budget": plan["budget"],
            "currency": plan["currency"],
        }
        if directory.exists():
            return dict(result, state="check_run", repeated=True)
        if time.time_ns() - plan["created"] > 900 * 10**9:
            raise ValueError("Plan expired. Prepare a new plan.")
        if items:
            status = self.item_status()["trade"]
        else:
            hero = self.snapshot()["hero"]
            if plan["token"] != hero["token"] or plan["league"] != hero["lastLeague"]:
                raise ValueError("Plan expired or build changed. Recompute the weights.")
            if result["pages"] != LEGACY_PAGES and hero.get("maxTradePages", 0) < result["pages"]:
                raise ValueError("Restart PoB with the updated trade bridge.")
            if plan.get("character_sha256"):
                if not self.allow_character:
                    raise ValueError("Character cache access requires --character.")
                match_live_character(self.runtime, plan["character_sha256"], hero)
            status = hero["trade"]
        if status != "ready":
            raise ValueError("PoB Trader: " + status)
        # One durable receipt BEFORE the call. A timeout is never a reason to resubmit.
        directory.mkdir(parents=True, exist_ok=False)
        atomic(directory / "plan.json", raw)
        atomic(self.store / "last.json", encode(result))
        try:
            ack = self.request(
                plan.get("token"),
                "items_start" if items else "start",
                id=run,
                jobs=plan["jobs"],
                pages=result["pages"],
                currency=CURRENCIES[plan["currency"]],
                league=plan["league"],
                limit=plan["budget"],
            )
        except (RuntimeError, OSError) as exc:
            return dict(result, state="unconfirmed", warning=str(exc))
        except ValueError as exc:
            return dict(result, state="rejected", warning=str(exc))
        return dict(result, submitted=True, state=ack["state"], reason=ack.get("reason"))

    def read(self, run, wait=0, *, items=False):
        if not re.fullmatch("[a-f0-9]{24}", run):
            raise ValueError("Invalid run ID.")
        folder = self.store / "runs" / run
        raw = (folder / "plan.json").read_bytes()
        if sha(raw)[:24] != run:
            raise ValueError("Run metadata changed.")
        plan = json.loads(raw)
        if (plan.get("kind") == "items") != items:
            raise ValueError("Wrong trade workflow for this run.")
        cache = folder / "results.json"
        deadline = time.monotonic() + wait
        while True:
            h = {} if items else self.snapshot()["hero"]
            if cache.exists():
                data = json.loads(cache.read_bytes())
            else:
                data = self.request(h.get("token"), "items_results" if items else "results", id=run)
            if items and data.get("run_id") != run:
                raise ValueError("Mismatched item search receipt.")
            if data["state"] == "complete":
                fresh = not cache.exists()
                if fresh:
                    atomic(cache, encode(data))
                if items:
                    if fresh or not (folder / "collected").is_file():
                        self.request(None, "items_collect", id=run)
                        atomic(folder / "collected", b"1")
                elif fresh or (h.get("tradeRun") == run and h.get("trade") == "review_previous_run"):
                    self.request(h["token"], "collect", id=run)
                if not items and h["token"] != plan["token"]:
                    raise ValueError(
                        "The live build changed. These results belong to the previous revision."
                    )
                break
            if data["state"] != "pending" or time.monotonic() >= deadline:
                break
            time.sleep(0.45)
        return plan, data, h

    def trials(self, source, params, groups, metrics):
        results = []
        base = None
        for start in range(0, len(groups) or 1, 100):
            chunk = groups[start : start + 100]
            swaps = [[{"slot": x["slot"], "raw": x["raw"]} for x in group] for group in chunk]
            data = self.evaluate(source, swaps=swaps, metrics=metrics, **params)
            now = compact(data["base"], metrics)
            if base is not None and base != now:
                raise ValueError("Unstable PoB baseline.")
            base = now
            results.extend(data["trials"])
        if len(results) != len(groups):
            raise ValueError("Incomplete simulation.")
        return base, results, data["hero"]

    def review(
        self,
        run,
        *,
        pair=None,
        budget=None,
        top=5,
        wait=0,
        metric=None,
        full=False,
        rules=None,
        profile=None,
        overrides=None,
        link_locale: TradeLocale | None = None,
    ):
        plan, data, h = self.read(run, wait)
        if data["state"] != "complete":
            return {k: v for k, v in data.items() if k != "results"}
        if link_locale is None and plan.get("link_locale") is not None:
            link_locale = TradeLocale.model_validate(plan["link_locale"])
        limit = plan["budget"] if budget is None else budget
        if not 0 < limit <= plan["budget"]:
            raise ValueError("Review budget cannot exceed the search budget.")
        source = self.source(h, plan.get("character_sha256"))
        if plan.get("contextId") and rules is not None and rules.model_dump() != plan.get("rules"):
            raise ValueError(
                "The bound plan has different rules. Use an explicit optimizer comparison."
            )
        if rules is None and plan.get("rules") is not None:
            rules = Rules.model_validate(plan["rules"])
        groups = list(batch_options(data["results"], limit, pair))
        weights = {j["slot"]: j["weights"] for j in plan["inputs"]}
        stats = set(METRICS) | {w["stat"] for ws in weights.values() for w in ws}
        if rules is not None:
            stats.update(EXTRA_STATS)
            stats.update(rules.minimums)
        params = plan["params"]
        if profile:
            if params.get("report") and (
                profile != params.get("profile") or (overrides or {}) != (params.get("overrides") or {})
            ):
                raise ValueError("Use a new optimization goal to change a bound market scenario.")
            params = dict(params, profile=profile, overrides=overrides)
        base, trials, hero = self.trials(source, params, groups, sorted(stats))
        rows = []
        links = {}
        for group, trial in zip(groups, trials, strict=True):
            values = trial.get("stats", {})
            diffs = {
                k: round((v / base[k] - 1) * 100, 3)
                for k, v in values.items()
                if type(v) in (float, int) and base.get(k, 0) > 0
            }
            flags = [trial["error"]] if "error" in trial else []
            if trial.get("unparsed"):
                flags.append("unparsed_mods")
            if "error" not in trial:
                flags.extend(violations(values, rules, base))
            ws = weights[group[0]["slot"]]
            score = sum(diffs.get(w["stat"], 0) * w["weightMult"] for w in ws) / sum(
                w["weightMult"] for w in ws
            )
            cost = sum(Decimal(str(x["price"])) for x in group)
            offers = []
            for index, item in enumerate(group):
                key = item["key"]
                offer = {"slot": item["slot"], "key": key, "cost": item["price"]}
                if trial.get("selectors"):
                    selector = trial["selectors"][index]
                    if selector.get("base"):
                        if key not in links:
                            links[key] = offer_urls(plan["league"], item, selector, link_locale)
                        offer.update(name=trial["names"][index], **links[key])
                offers.append(offer)
            rows.append(
                {
                    "name": " + ".join(trial.get("names", [])),
                    "cost": float(cost),
                    "left": round(limit - float(cost), 6),
                    "offers": offers,
                    "changes": diffs,
                    "stats": values,
                    "score": diffs.get(metric, 0) if metric else round(score, 3),
                    "flags": flags,
                    "checks": [],
                    "unparsed": trial.get("unparsed", []),
                }
            )
        if self.snapshot()["hero"]["token"] != plan["token"]:
            raise ValueError("Live build changed during evaluation.")
        if plan.get("character_sha256"):
            match_live_character(self.runtime, plan["character_sha256"], h)
        result = {
            "run_id": run,
            "state": "complete",
            "contextId": plan.get("contextId"),
            "source": "character" if plan.get("character_sha256") else "live",
            "pages": plan.get("pages", LEGACY_PAGES),
            "character_sha256": plan.get("character_sha256"),
            "baselineFlags": violations(base, rules),
            "excludedByReason": dict(Counter(flag for r in rows for flag in r["flags"])),
            "hero": hero,
            "base": base,
            "budget": limit,
            "currency": plan["currency"],
            "league": plan["league"],
            "tradeUrlKind": "filtered_search",
            "searchUrls": {
                job["slot"]: trade_urls(plan["league"], json.loads(job["body"])["query"], link_locale)
                for job in plan["jobs"]
            },
            "checked": len(rows),
            "received": sum(len(g["rows"]) for g in data["results"]),
            "coverage": review_coverage(
                plan["jobs"], data["results"], rows, plan.get("pages", LEGACY_PAGES)
            ),
        }
        if full:
            return result, plan, source, rows, groups, data
        allowed = sorted((r for r in rows if not r["flags"]), key=lambda r: (-r["score"], r["cost"]))
        result["bestSingles"] = [r for r in allowed if len(r["offers"]) == 1][:top]
        result["bestPairs"] = [r for r in allowed if len(r["offers"]) == 2][:top]
        result["eligible"] = len(allowed)
        keys = {x["key"] for row in result["bestSingles"] + result["bestPairs"] for x in row["offers"]}
        result["items"] = {r["key"]: r["raw"][:2048] for g in groups for r in g if r["key"] in keys}
        return result
