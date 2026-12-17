"""Typed filters for a price-sorted PoB search. The server owns the envelope and price ceiling."""

from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, model_validator

Stat = Annotated[str, Field(pattern=r"^[a-z_]+\.[a-zA-Z0-9_.]+$", max_length=100)]
Number = Annotated[float, Field(allow_inf_nan=False)]


class Bounds(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    min: Number | None = None
    max: Number | None = None

    @model_validator(mode="after")
    def ordered(self):
        if (self.min is None and self.max is None) or (
            self.max is not None and self.min is not None and self.min > self.max
        ):
            raise ValueError("Provide at least one bound, with min <= max.")
        return self


class SlotFilter(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    category: Annotated[str, Field(pattern=r"^[a-z0-9_.]+$", max_length=60)]
    stats: dict[Stat, Bounds] = Field(min_length=1, max_length=30)
    base: (
        Annotated[str, Field(min_length=1, max_length=96, description="Exact English PoB base name.")]
        | None
    ) = None
    pdps: Bounds | None = None

    def query(self, currency, budget):
        filters = {
            "type_filters": {"filters": {"category": {"option": self.category}}},
            "trade_filters": {"filters": {"price": {"option": currency, "max": budget}}},
        }
        if self.pdps:
            filters["equipment_filters"] = {
                "filters": {"pdps": self.pdps.model_dump(exclude_none=True)}
            }
        stats = [{"id": k, "value": v.model_dump(exclude_none=True)} for k, v in self.stats.items()]
        query = {
            "status": {"option": "securable"},
            "filters": filters,
            "stats": [{"type": "and", "filters": stats}],
        }
        if self.base:
            query["type"] = self.base
        return query
