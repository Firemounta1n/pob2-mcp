"""Shared upgrade choices and conflict checks for budget and equipment searches."""

from dataclasses import dataclass
from decimal import Decimal

from .models import Equip, Skill, Tree


def target(c):
    if isinstance(c, Equip):
        return ("item", c.slot)
    if isinstance(c, Skill):
        return ("gem", c.group, c.gem)
    return ("node", c.node, c.action)


@dataclass
class Pick:
    key: str
    cost: Decimal
    changes: list
    listing: dict | None = None

    @property
    def kinds(self):
        return {
            ("jewel" if c.slot.startswith("Jewel ") else "equipment")
            if isinstance(c, Equip)
            else "tree"
            if isinstance(c, Tree)
            else "active"
            if c.name is None
            else "support"
            for c in self.changes
        }

    def claims(self):
        keys = {target(c) for c in self.changes}
        for c in self.changes:
            if isinstance(c, Equip) and c.id:
                keys.add(("inventory", c.id))
        if self.listing:
            keys.add(("listing", self.listing["key"]))
        if "tree" in self.kinds:
            keys.add(("tree",))
        return keys


def compatible(combo):
    if sum(len(p.changes) for p in combo) > 64:
        return False
    used = set()
    for pick in combo:
        keys = pick.claims()
        if used.intersection(keys):
            return False
        used.update(keys)
    return True
