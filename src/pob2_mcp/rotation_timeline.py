"""Event clock for one isolated, deterministic single-target script."""

from collections import Counter

from .encounter import finite
from .rotation_events import EPS, Events
from .rotation_inputs import Pause, Use
from .rotation_strikes import mean_windows

MAX_STEPS = 1500
VITALS = ("life", "mana")


class Clock:
    def __init__(
        self,
        script,
        actions,
        values,
        pools,
        seconds,
        swap_seconds,
        checkpoints,
        timeline_limit,
        triggers,
        seed,
        budget,
    ):
        self.script, self.actions, self.values = script, actions, values
        self.end, self.swap, self.limit = seconds, swap_seconds, timeline_limit
        self.now = 0.0
        self.pools = pools
        self.stock = {k: script.initial.get(k, 0) for k in pools}
        if any(self.stock[k] > p.cap for k, p in pools.items()):
            raise ValueError("Initial counter exceeds its cap.")
        self.expires = {k: p.duration for k, p in pools.items() if p.duration and self.stock[k]}
        self.locked = {}
        self.blocked_during = set()
        self.last_gain = {k: 0.0 for k in self.stock}
        self.ready = {}
        self.queue = Events(self, triggers, seed, budget)
        self.damage = Counter()
        self.contact = Counter()
        self.completed = Counter()
        self.started = Counter()
        self.checks = {at: 0.0 for at in sorted(set(checkpoints))}
        self.partial = Counter()
        self.strike_partial = Counter()
        self.strikes = Counter()
        self.strike_partial_by_action = Counter()
        self.unknown_strikes = False
        self.first = {}
        self.timeline = []
        self.blocked = []
        self.events = 0
        self.steps = 0
        self.status = "complete"
        self.waited = self.swapped = 0.0
        self.active = next(
            self.select(self.key(step))[1]
            for step in script.opening + script.loop
            if not isinstance(step, Pause)
        )
        self.vitals = {}
        self.spent = Counter()
        self.recovered = Counter()
        self.clipped = Counter()
        for key in VITALS:
            amount = getattr(script, key)
            cap = self.active[key + "Cap"]
            if amount is not None and amount > cap:
                raise ValueError("Starting Life or Mana exceeds the first action's unreserved pool.")
            self.vitals[key] = cap if amount is None else amount
        if self.vitals["life"] <= 0:
            raise ValueError("A rotation requires positive starting Life.")
        self.start = dict(self.vitals)
        self.low = dict(self.vitals)

    @staticmethod
    def key(step):
        return step.action if isinstance(step, Use) else step

    def log(self, kind, **details):
        self.events += 1
        if len(self.timeline) < self.limit:
            self.timeline.append({"at": self.now, "type": kind, **details})

    def add_vital(self, key, delta):
        current = self.vitals[key]
        new = max(0, min(self.active[key + "Cap"], current + delta))
        self.vitals[key] = new
        self.low[key] = min(self.low[key], new)
        self.recovered[key] += new - current

    def advance(self, seconds):
        target = self.now + seconds
        return self.queue.advance(min(target, self.end)) and self.now + EPS >= target

    def advance_segment(self, until):
        """One recovery context. Persistent effects can overlap any action or wait."""
        start = self.now
        rate = self.active["lifeRate"]
        if rate < 0:
            until = min(until, start + self.vitals["life"] / -rate)
        dt = until - start
        for key in VITALS:
            self.add_vital(key, self.active[key + "Rate"] * dt)
        self.queue.integrate(dt)
        for key, t in list(self.expires.items()):
            if t <= until + EPS:
                self.stock[key] = 0
                del self.expires[key]
        for key in self.stock:
            if key.startswith("Glory"):
                decay = max(0, until - max(start, self.last_gain[key] + 15))
                self.stock[key] = max(0, self.stock[key] - 2 * decay)
        self.now = until
        if self.vitals["life"] <= EPS:
            self.status = "life_depleted"
            self.log("life_depleted")
            return False
        return True

    def delay(self, seconds, reason):
        before = self.now
        self.log(reason, seconds=min(seconds, self.end - before))
        complete = self.advance(seconds)
        if reason == "swap":
            self.swapped += self.now - before
        else:
            self.waited += self.now - before
        return complete

    def select(self, name):
        for i, cond in enumerate(self.actions[name].conditions, 1):
            if all(self.stock[k] + EPS >= n for k, n in cond.when.items()):
                return i, self.values[name][i]
        return 0, self.values[name][0]

    def issue(self, v, secondary=None):
        for key in v.get("exactCharges", []):
            if self.stock[key] > v["spend"][key]:
                return "charge_snapshot_mismatch_" + key, None
        for kind in ("requires", "spend"):
            for key, amount in v[kind].items():
                if self.stock[key] + EPS < amount:
                    return key, None
        key = ("secondary", secondary) if secondary else v["selection"]["group"]
        left = self.ready.get(key, 0) - self.now
        if left > EPS:
            return "cooldown", left
        for key in VITALS:
            required = v[key] + (1 if key == "life" else 0)
            missing = required - (
                self.vitals[key] if secondary else min(self.vitals[key], v[key + "Cap"])
            )
            if missing > EPS:
                rate = self.active[key + "Rate"]
                cap = min(self.active[key + "Cap"], v[key + "Cap"])
                wait = missing / rate if rate > 0 and required <= cap else None
                return key, wait
        return None, None

    def block(self, name, reason, policy):
        entry = {"action": name, "at": self.now, "reason": reason}
        if len(self.blocked) < self.limit:
            self.blocked.append(entry)
        self.log("blocked", action=name, reason=reason)
        if policy == "skip":
            return True
        self.status = "blocked"
        return False

    def switch(self, v):
        self.active = v
        for key in VITALS:
            excess = max(0, self.vitals[key] - v[key + "Cap"])
            self.clipped[key] += excess
            self.vitals[key] -= excess
            self.low[key] = min(self.low[key], self.vitals[key])

    def pay(self, v):
        for k, n in v["spend"].items():
            self.stock[k] -= n
        for key in VITALS:
            self.vitals[key] = max(0, self.vitals[key] - v[key])
            self.spent[key] += v[key]
            self.low[key] = min(self.low[key], self.vitals[key])

    def grant(self, v, action):
        if v.get("gloryLock"):
            self.locked["Glory" + str(v["selection"]["group"])] = self.now + v["gloryLock"]
        self.gain(v["gain"], action)

    def gain(self, gains, action):
        for k, n in gains.items():
            if k in self.blocked_during:
                self.log("gain_blocked", counter=k, amount=n)
                continue
            if self.locked.get(k, 0) > self.now + EPS:
                continue
            self.stock[k] = min(self.pools[k].cap, self.stock[k] + n)
            self.last_gain[k] = self.now
            if k.startswith("Glory"):
                self.locked[k] = self.now + 0.5
            if self.pools[k].duration:
                self.expires[k] = self.now + self.pools[k].duration
        for k in VITALS:
            self.add_vital(k, getattr(action, k + "_gain"))

    def use(self, step):
        name = self.key(step)
        policy = (step.on_block if isinstance(step, Use) else None) or self.script.on_block
        _, v = self.select(name)
        group = v["selection"]["group"]
        target = v["selection"]["weaponSet"]
        # A skipped action that is already unavailable takes no time.
        if policy == "skip" and (reason := self.issue(v)[0]):
            return self.block(name, reason, policy)
        if (
            self.active["selection"]["weaponSet"] != target
            and self.swap
            and (not self.delay(self.swap, "swap") or self.now >= self.end - EPS)
        ):
            return False
        # Re-evaluate conditions after every wait. A buff may expire while
        # waiting for a cooldown or mana, changing both cost and cast time.
        for _ in range(12001):
            idx, v = self.select(name)
            reason, wait = self.issue(v)
            if not reason:
                break
            if policy == "wait" and self.queue.heap and self.queue.rules:
                pending = self.queue.heap[0][0] - self.now
                if wait is not None:
                    wait = min(wait, pending)
                elif any(
                    reason in r.gain
                    or getattr(r, reason + "_gain", 0)
                    or (
                        r.effect
                        and (
                            reason in self.actions[r.effect].gain
                            or getattr(self.actions[r.effect], reason + "_gain", 0)
                        )
                    )
                    for r in self.queue.rules.values()
                ):
                    wait = pending
            if policy != "wait" or wait is None:
                return self.block(name, reason, policy)
            if self.expires:
                wait = min(wait, min(self.expires.values()) - self.now)
            if not self.delay(wait, "wait_" + reason) or self.now >= self.end - EPS:
                return False
        else:
            raise ValueError("Rotation readiness failed to converge.")
        start = self.now
        self.switch(v)
        self.pay(v)
        self.started[name] += 1
        self.ready[group] = start + v["cooldown"]
        self.log(
            "start",
            action=name,
            condition=idx,
            weaponSet=target,
            paid={k: v[k] for k in VITALS},
            spend=v["spend"],
            **self.vitals,
        )
        action = self.actions[name]
        self.blocked_during = set(v.get("facts", {}).get("blockedDuring", ()))
        if v.get("gloryLock"):
            self.blocked_during.add("Glory" + str(group))
        self.queue.emit("during", name, v["time"])
        offsets = v.get("strikeOffsets", [])
        if offsets:
            self.queue.emit("strike", name, offsets)
        complete = self.advance(v["time"])
        self.blocked_during.clear()
        if action.mode == "burst":
            self.unknown_strikes |= not bool(offsets)
            self.strikes[name] += sum(start + x <= self.now + EPS for x in offsets)
            # A second, explicitly approximate view shows sensitivity to the
            # window boundary. Never count an incomplete use as a whole one.
            for at in {*self.checks, self.end}:
                if at > start and (not complete or at + EPS < self.now):
                    self.partial[at] += v["damage"] * (min(at, self.now) - start) / v["time"]
                    amount = v["damage"] * sum(
                        w
                        for offset, w in zip(offsets, v.get("strikeFractions", []), strict=True)
                        if start + offset <= min(at, self.now) + EPS
                    )
                    self.strike_partial[at] += amount
                    if at == self.end:
                        self.strike_partial_by_action[name] += amount
        if not complete:
            self.log("incomplete", action=name)
            return False
        self.completed[name] += 1
        self.first.setdefault(name, self.now)
        self.queue.apply_damage(name, v)
        self.grant(v, action)
        self.log("finish", action=name, counters=self.stock.copy(), **self.vitals)
        self.queue.emit("finish", name)
        return True

    def play(self, steps):
        for step in steps:
            if self.now >= self.end - EPS:
                return False
            self.steps += 1
            if self.steps > MAX_STEPS:
                raise ValueError("Rotation exceeds the step limit. Shorten the requested window.")
            if isinstance(step, Pause):
                if not self.delay(step.wait, "pause"):
                    return False
            elif not self.use(step):
                return False
        return True

    def run(self):
        self.advance(0)
        if self.play(self.script.opening) and self.script.loop:
            while self.now < self.end - EPS:
                start = self.now
                if not self.play(self.script.loop):
                    break
                if self.now <= start + EPS:
                    self.status = "stalled"
                    break
        last = self.now
        if self.status != "life_depleted" and self.now < self.end:
            self.advance(self.end - self.now)
        total = finite(sum(self.damage.values()))
        return {
            "name": self.script.name,
            **self.queue.report(),
            "status": self.status,
            "damage": total,
            "linearBurstEstimate": finite(total + self.partial[self.end]),
            "strikeDamage": finite(total + self.strike_partial[self.end]),
            "strikes": dict(self.strikes),
            "unfinishedStrikeDamage": dict(self.strike_partial_by_action),
            "unknownStrikeTiming": self.unknown_strikes,
            "averageDps": finite(total / self.end),
            "firstCompletion": self.first,
            "started": dict(self.started),
            "completed": dict(self.completed),
            "byAction": dict(self.damage),
            "contactSeconds": dict(self.contact),
            "lastStepAt": last,
            "waitSeconds": self.waited,
            "swapSeconds": self.swapped,
            "blocked": self.blocked,
            "timeline": self.timeline,
            "timelineTruncated": self.events > self.limit,
            "counters": self.stock,
            "life": self.vitals["life"],
            "mana": self.vitals["mana"],
            "resources": {
                k: {
                    "initial": self.start[k],
                    "end": self.vitals[k],
                    "minimum": self.low[k],
                    "spent": self.spent[k],
                    "netRecovered": self.recovered[k],
                    "lostToCapChange": self.clipped[k],
                }
                for k in VITALS
            },
            "checkpoints": [
                {
                    "at": at,
                    "damage": finite(value),
                    "averageDps": finite(value / at),
                    "linearBurstEstimate": finite(value + self.partial[at]),
                    "strikeDamage": finite(value + self.strike_partial[at]),
                }
                for at, value in self.checks.items()
            ],
        }


def simulate(
    script,
    actions,
    values,
    pools,
    seconds,
    swap_seconds,
    checkpoints,
    timeline_limit,
    *,
    triggers=None,
    seed=0,
    trials=1,
    budget=None,
):
    budget = budget if budget is not None else [120000]

    def trial(i):
        return Clock(
            script,
            actions,
            values,
            pools,
            seconds,
            swap_seconds,
            checkpoints,
            timeline_limit if i == 0 else 0,
            triggers or {},
            seed + i,
            budget,
        ).run()

    first = trial(0)
    if trials > 1:
        rows = [first] + [trial(i) for i in range(1, trials)]
        totals = sorted(row["damage"] for row in rows)
        first["distribution"] = {
            "meanWindows": mean_windows(rows, seconds),
            "meanStrikeDamage": sum(row["strikeDamage"] for row in rows) / trials,
            "meanLinearBurstEstimate": sum(row["linearBurstEstimate"] for row in rows) / trials,
            "trials": trials,
            "meanDamage": sum(totals) / trials,
            "p10Damage": totals[int((trials - 1) * 0.1)],
            "p90Damage": totals[int((trials - 1) * 0.9)],
            "status": dict(Counter(row["status"] for row in rows)),
            "meanProcs": {k: sum(r["procs"][k]["fired"] for r in rows) / trials for k in triggers},
            "meanByAction": {k: sum(r["byAction"].get(k, 0) for r in rows) / trials for k in actions},
        }
        first["unknownStrikeTiming"] = any(row["unknownStrikeTiming"] for row in rows)
    return first
