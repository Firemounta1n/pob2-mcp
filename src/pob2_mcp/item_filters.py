"""Build-independent trade2 item filters. The caller owns the envelope and submission."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator, validate_call

from .filters import Bounds, Stat
from .trade_links import BaseName

_USES = "pseudo.pseudo_number_of_uses_remaining"
_MAX_STATS = 30
_Currency = Literal["divine", "chaos", "exalted"]
_Budget = Annotated[float, Field(gt=0, le=1e9, allow_inf_nan=False)]


class ItemFilters(BaseModel):
    """Choose an item by English base, name, category or numeric trade stats."""

    model_config = ConfigDict(extra="forbid", strict=True)

    base: BaseName | None = None
    name: BaseName | None = None
    category: Annotated[str, Field(pattern=r"^[a-z0-9_]+(\.[a-z0-9_]+)*$", max_length=60)] | None = None
    rarity: Literal["normal", "magic", "rare", "unique", "uniquefoil", "nonunique"] | None = None
    item_level: Bounds | None = None
    corrupted: bool | None = None
    stats: dict[Stat, Bounds] = Field(default_factory=dict, max_length=_MAX_STATS)
    uses_remaining: int | None = Field(default=None, ge=1, le=10, description="Minimum tablet uses.")

    @model_validator(mode="after")
    def checked(self):
        if not (self.base or self.name or self.category or self.stats):
            raise ValueError("Provide a base, name, category or at least one stat.")
        if self.item_level:
            for value in (self.item_level.min, self.item_level.max):
                if value is not None and not (1 <= value <= 100 and value.is_integer()):
                    raise ValueError("Item levels must be whole numbers from 1 to 100.")
        if self.uses_remaining is not None:
            if _USES in self.stats:
                raise ValueError("Specify tablet uses in uses_remaining or stats, not both.")
            if len(self.stats) == _MAX_STATS:
                raise ValueError("The tablet uses filter counts towards the 30-stat limit.")
        return self

    @validate_call(config=ConfigDict(strict=True))
    def query(self, currency: _Currency, budget: _Budget) -> dict:
        """Return a fresh inner query with a fixed instant-buy status and price ceiling."""
        filters = {"trade_filters": {"filters": {"price": {"option": currency, "max": budget}}}}
        types = {}
        if self.category:
            types["category"] = {"option": self.category}
        if self.rarity:
            types["rarity"] = {"option": self.rarity}
        if self.item_level:
            types["ilvl"] = self.item_level.model_dump(exclude_none=True)
        if types:
            filters["type_filters"] = {"filters": types}
        if self.corrupted is not None:
            option = "true" if self.corrupted else "false"
            filters["misc_filters"] = {"filters": {"corrupted": {"option": option}}}
        mods = [{"id": k, "value": v.model_dump(exclude_none=True)} for k, v in self.stats.items()]
        if self.uses_remaining is not None:
            mods.append({"id": _USES, "value": {"min": self.uses_remaining}})
        result = {
            "status": {"option": "securable"},
            "stats": [{"type": "and", "filters": mods}],
            "filters": filters,
        }
        if self.base:
            result["type"] = self.base
        if self.name:
            result["name"] = self.name
        return result
