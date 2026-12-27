"""A hypothetical loadout shared by detached searches. No receipt, save or live mutation."""

import hashlib
import json
import re
from typing import Annotated

from pydantic import AfterValidator, Field

from .models import Equip


def _unique(items):
    slots, ids = set(), set()
    for item in items:
        if not item.slot.strip() or item.slot.startswith("Jewel "):
            raise ValueError("Use equipment slots only. Test passive jewels in the jewel optimizer.")
        if item.slot in slots or (item.id and item.id in ids):
            raise ValueError("Use each equipment slot and inventory item once.")
        if item.text is not None and (
            not item.text.startswith("Rarity: ")
            or len(item.text.encode()) > 32768
            or re.search(r"\x00|[\r\n]Unique ID:", item.text)
        ):
            raise ValueError("Use complete English PoB item text without listing identifiers.")
        slots.add(item.slot)
        ids.add(item.id)
    return items


AfterEquipping = Annotated[
    list[Equip],
    Field(
        min_length=1,
        max_length=10,
        description=(
            "Optional second pass only. Repeat these exact equip operations on each detached "
            "baseline and trial. Pin the source and group. Compare the full bundle separately "
            "on the original. No pricing, new source or changes to the editor."
        ),
    ),
    AfterValidator(_unique),
]


def stage_equipment(snapshot, builds, items):
    """Attach the same gear to each worker load, keeping the source identity unchanged."""
    if not items:
        return {}
    if any(not b.group or not (b.sha256 or b.token) for b in builds):
        raise ValueError("For after_equipping reuse the pinned group and revision from pob_context.")
    changes = [item.model_dump(exclude_none=True) for item in _unique(items)]
    snapshot["afterEquipment"] = changes
    return {
        "afterEquipping": {
            "slots": [item.slot for item in items],
            "equipmentSha256": hashlib.sha256(
                json.dumps(changes, sort_keys=True, separators=(",", ":")).encode()
            ).hexdigest(),
            "relativeTo": "hypothetical_equipment",
            "next": (
                "These deltas exclude the gear itself. Recheck all goals on the original with "
                "pob_test_changes and pob_optimize_budget. Price the gear once and check lost grants."
            ),
        }
    }
