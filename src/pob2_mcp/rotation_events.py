"""One target. Explicit events schedule effects, never infer proc rates from player DPS."""

import heapq
import random
from collections import Counter, defaultdict
from dataclasses import dataclass

EPS = 1e-8
PERSISTENT = {"dps", "dot"}
MAX_EVENTS = 12000


def validate_events(actions, rules, seconds, trials, comparisons):
    seen = set()
    edges = defaultdict(set)
    if trials * comparisons > 512:
        raise ValueError("Too many trials across scripts and alternatives (maximum 512).")
    if trials > 1 and not any(0 < r.chance < 1 for r in rules.values()):
        raise ValueError("Repeated trials need a probabilistic event.")
    for r in rules.values():
        if r.source:
            source = actions.get(r.source)
            if source is None:
                raise ValueError("Unknown event source.")
            if r.event == "strike" and source.mode != "burst":
                raise ValueError("A strike event requires a burst source.")
            if r.event in ("expire", "tick") and source.mode not in PERSISTENT:
                raise ValueError("Only persistent effects tick and expire.")
            if source.secondary and r.event in ("finish", "during"):
                raise ValueError("Secondary effects cannot generate manual action events.")
        if r.times and r.times[-1] > seconds:
            raise ValueError("Scheduled events must be inside the encounter.")
        if r.while_active and (
            r.while_active not in actions or actions[r.while_active].mode not in PERSISTENT
        ):
            raise ValueError("while_active needs a persistent effect.")
        if r.extend:
            a = actions.get(r.extend.target)
            if not a or a.secondary or a.mode != "dps":
                raise ValueError("Extend a primary persistent effect.")
        if r.effect:
            if r.effect not in actions or not actions[r.effect].secondary:
                raise ValueError("A rule can activate only a declared secondary.")
            if r.source:
                edges[r.source].add(r.effect)
            seen.add(r.effect)
    if any(v.secondary and k not in seen for k, v in actions.items()):
        raise ValueError("Every secondary needs a trigger rule.")
    for target in {r.extend.target for r in rules.values() if r.extend}:
        if (
            len({r.extend.max_extra for r in rules.values() if r.extend and r.extend.target == target})
            > 1
        ):
            raise ValueError("Use one extension limit per target.")

    def visit(name, path):
        if name in path:
            raise ValueError("Recursive secondary effect chain.")
        for nxt in edges.get(name, ()):
            visit(nxt, path | {name})

    for key in edges:
        visit(key, set())


@dataclass
class Active:
    name: str
    group: int
    start: float
    duration: float
    end: float
    damage: float
    contact: float
    lock: bool


class Events:
    """Expiry precedes a coincident tick. Replacing an instance cancels its pending events."""

    def __init__(self, clock, rules, seed, budget):
        self.c = clock
        self.rules = rules
        self.active = {}
        self.heap = []
        self.serial = self.sequence = 0
        self.budget = budget
        self.index = defaultdict(list)
        self.ready = {}
        self.stats = {}
        self.triggered = Counter()
        self.extended = Counter()
        self.peak = Counter()
        self.seconds = Counter()
        self.rng = {}
        for name, r in sorted(rules.items()):
            self.index[(r.event, r.source)].append(name)
            self.stats[name] = Counter(attempts=0, fired=0)
            self.rng[name] = random.Random(f"{seed}/{name}")
            for t in r.times or ():
                self.push(t, "event", name)

    def push(self, at, kind, key, instance=None):
        if at > self.c.end + EPS:
            return
        self.serial += 1
        self.budget[0] -= 1
        if self.serial > MAX_EVENTS or self.budget[0] < 0:
            raise ValueError(
                "Event limit exceeded. Shorten the window, reduce trials or tick frequency."
            )
        priority = 0 if kind == "expire" else 1
        heapq.heappush(self.heap, (min(at, self.c.end), priority, self.serial, kind, key, instance))

    def advance(self, until):
        c = self.c
        while self.heap and self.heap[0][0] <= until + EPS:
            at, _, _, kind, key, uid = heapq.heappop(self.heap)
            if not c.advance_segment(max(c.now, min(until, at))):
                return False
            if kind == "expire":
                item = self.active.get(uid)
                if item and item.end <= c.now + EPS:
                    del self.active[uid]
                    if self.rules:
                        c.log("expire", action=item.name)
                    self.emit("expire", item.name)
            elif kind == "tick":
                if uid in self.active and self.active[uid].end > c.now + EPS:
                    self.attempt(key)
                    self.push(at + self.rules[key].interval, "tick", key, uid)
            elif kind == "fire":
                self.fire(key, uid)
            else:
                self.attempt(key)
        return c.advance_segment(until)

    def integrate(self, dt):
        if dt <= 0:
            return
        c = self.c
        for item in self.active.values():
            self.seconds[item.name] += dt
            c.contact[item.name] += dt * item.contact
            rate = item.damage * item.contact
            c.damage[item.name] += dt * rate
            for t in c.checks:
                c.checks[t] += max(0, min(t - c.now, dt)) * rate

    def apply_damage(self, name, v):
        c = self.c
        a = c.actions[name]
        if a.mode not in PERSISTENT:
            c.damage[name] += v["damage"]
            for t in c.checks:
                if c.now <= t + EPS:
                    c.checks[t] += v["damage"]
            return
        group = v["selection"]["group"]
        same = [
            uid
            for uid, it in self.active.items()
            if (
                it.name == name
                if a.secondary
                else it.group == group and not c.actions[it.name].secondary
            )
        ]
        if len(same) >= a.max_active:
            del self.active[same.pop(0)]
            if self.rules:
                c.log("replace", action=name)
        self.peak[name] = max(self.peak[name], len(same) + 1)
        self.sequence += 1
        uid = self.sequence
        item = Active(
            name,
            group,
            c.now,
            v["duration"],
            c.now + v["duration"],
            v["damage"],
            1 if a.contact is None else a.contact,
            bool(v.get("gloryLock")),
        )
        self.active[uid] = item
        self.push(item.end, "expire", name, uid)
        for key in self.index["tick", name]:
            self.push(c.now + self.rules[key].interval, "tick", key, uid)

    def emit(self, event, name, duration=None):
        for key in self.index[event, name]:
            if event == "strike":
                for offset in duration:
                    self.push(self.c.now + offset, "event", key)
            elif event == "during":
                n = self.rules[key].attempts
                for i in range(1, n + 1):
                    self.push(self.c.now + duration * i / n, "event", key)
            else:
                self.attempt(key)

    def attempt(self, key):
        c, r, rec = self.c, self.rules[key], self.stats[key]
        rec["attempts"] += 1
        if r.while_active and not any(
            x.name == r.while_active and x.end > c.now + EPS for x in self.active.values()
        ):
            rec["inactive"] += 1
            return
        if any(c.stock[k] + EPS < n for k, n in r.requires.items()):
            rec["requirements"] += 1
            return
        if self.ready.get(key, 0) > c.now + EPS:
            rec["cooldown"] += 1
            return
        rec["eligible"] += 1
        if rec["eligible"] % r.every:
            return
        if r.chance < 1 and self.rng[key].random() >= r.chance:
            rec["missed"] += 1
            return
        self.ready[key] = c.now + r.cooldown
        if r.delay:
            if c.now + r.delay > c.end + EPS:
                rec["outsideWindow"] += 1
            # A delayed benefit qualified against the current instance must
            # never extend a later recast of the same primary.
            target = (
                next((uid for uid, it in self.active.items() if it.name == r.extend.target), None)
                if r.extend
                else None
            )
            self.push(c.now + r.delay, "fire", key, target)
        else:
            self.fire(key)

    def extend(self, spec, rec, expected):
        c = self.c
        for uid, item in self.active.items():
            if expected != "current" and uid != expected:
                continue
            if item.name != spec.target or item.end <= c.now + EPS:
                continue
            cap = item.start + item.duration * (1 + spec.max_extra)
            new_end = min(cap, item.end + item.duration * spec.fraction)
            if new_end <= item.end + EPS:
                rec["atCap"] += 1
                return
            self.extended[item.name] += new_end - item.end
            item.end = new_end
            if item.lock:
                c.locked["Glory" + str(item.group)] = item.end
            self.push(item.end, "expire", item.name, uid)
            c.log("extend", action=item.name, until=item.end)
            return
        rec["noExtensionTarget"] += 1

    def fire(self, key, expected="current"):
        c, r, rec = self.c, self.rules[key], self.stats[key]
        if r.effect:
            name = r.effect
            idx, v = c.select(name)
            reason = c.issue(v, secondary=name)[0]
            if reason:
                rec["blocked"] += 1
                rec["blocked_" + reason] += 1
                c.log("trigger_blocked", rule=key, action=name, reason=reason)
                return
            c.pay(v)
            c.ready[("secondary", name)] = c.now + v["cooldown"]
            self.triggered[name] += 1
            c.first.setdefault(name, c.now)
            self.apply_damage(name, v)
            c.grant(v, c.actions[name])
            c.log(
                "trigger",
                rule=key,
                action=name,
                condition=idx,
                paid={"life": v["life"], "mana": v["mana"]},
                **c.vitals,
            )
        else:
            c.log("trigger", rule=key)
        rec["fired"] += 1
        if r.extend:
            self.extend(r.extend, rec, expected)
        c.gain(r.gain, r)

    def report(self):
        if not self.rules:
            return {}
        return {
            "triggered": dict(self.triggered),
            "procs": {k: dict(s) for k, s in self.stats.items()},
            "extendedSeconds": dict(self.extended),
            "peakActive": dict(self.peak),
            "instanceSeconds": dict(self.seconds),
            "remainingEffects": [{"action": i.name, "expiresAt": i.end} for i in self.active.values()],
        }
