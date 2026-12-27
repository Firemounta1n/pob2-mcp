"""Permutations of real equipped copies. Never borrow a second copy, change sets or move jewels."""

from itertools import permutations, product

from .gear_inventory import _read_set


def worn(xml, after=None):
    """Match the detached worker's staged loadout without changing the source XML."""
    _, _, slots, inventory = _read_set(xml)
    result = {slot: inventory[i] for slot, i in slots.items() if inventory.get(i)}
    for change in after or []:
        if change.slot not in slots or not (change.text or inventory.get(change.id)):
            raise ValueError("A staged slot or inventory item is unavailable.")
        result[change.slot] = change.text or inventory[change.id]
    return result


def families(texts):
    rings = tuple(s for s in ("Ring 1", "Ring 2", "Ring 3") if s in texts)
    if len(rings) > 1:
        yield rings
    for suffix in ("", " Swap", " Set 3"):
        pair = tuple("Weapon " + hand + suffix for hand in ("1", "2"))
        if all(s in texts for s in pair):
            yield pair


def placements(texts, slots=None, limit=48):
    """Return all bounded simultaneous hand and ring moves, in original source coordinates."""
    groups = [f for f in families(texts) if slots is None or set(f).intersection(slots)]
    moves = []
    seen = set()
    for orders in product(*(permutations(f) for f in groups)):
        move = {
            dest: source
            for members, sources in zip(groups, orders, strict=True)
            for dest, source in zip(members, sources, strict=True)
            if texts[source] != texts[dest]
        }
        signature = tuple((k, texts[v]) for k, v in move.items())
        if not move or signature in seen:
            continue
        if len(moves) == limit:
            return moves, True
        moves.append(move)
        seen.add(signature)
    return moves, False


def ring_layouts(texts, purchases):
    """Map destination to ('owned', source slot) or ('new', supplied key).

    Include both ways to keep one original in a two-ring set. One physical
    item can only appear once and every purchased ring must be used.
    """
    rings = tuple(s for s in ("Ring 1", "Ring 2", "Ring 3") if s in texts)
    if len(rings) < 2 or len(purchases) > len(rings):
        return
    sources = [("owned", s) for s in rings] + [("new", key) for key in purchases]
    for order in permutations(sources, len(rings)):
        if sum(kind == "new" for kind, _ in order) != len(purchases):
            continue
        yield {
            dest: (kind, key)
            for dest, (kind, key) in zip(rings, order, strict=True)
            if kind == "new" or texts[dest] != texts[key]
        }


def equip_raw(slot, text):
    return {"slot": slot, "raw": text}


def move_group(texts, move):
    return [equip_raw(dest, texts[src]) for dest, src in move.items()]
