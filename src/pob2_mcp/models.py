"""MCP command schema. All positions are one-based except the empty item ID."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

Name = Annotated[str, Field(min_length=1, max_length=128)]
Minimum = Annotated[int, Field(ge=0)]
Token = Annotated[str, Field(pattern="^[a-f0-9]{32}$")]
Digest = Annotated[str, Field(pattern="^[a-f0-9]{64}$")]
Index = Annotated[int, Field(gt=0, le=2147483647)]


class Operation(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Step(Operation):
    id: Index
    set: Literal[0, 1, 2, 3]


class Plan(Operation):
    """Detached only. List dependents too. Add each connector before its children."""

    refund: Annotated[list[Index], Field(max_length=12)]
    add: Annotated[list[Step], Field(max_length=12)]


class Tree(Operation):
    op: Literal["tree"]
    action: Literal["allocate", "remove", "attribute"]
    node: Index
    attribute: Name | None = None

    @model_validator(mode="after")
    def valid(self):
        if (self.action == "attribute") != (self.attribute is not None):
            raise ValueError("Use attribute only with action=attribute.")
        return self


class Equip(Operation):
    op: Literal["equip"]
    slot: Name
    id: Minimum | None = None
    text: Annotated[str, Field(min_length=1, max_length=16000)] | None = None

    @model_validator(mode="after")
    def valid(self):
        if (self.text is None) == (self.id is None):
            raise ValueError("Provide item text or inventory id (0 to unequip).")
        return self


class Skill(Operation):
    op: Literal["skill"]
    group: Index
    main: Literal[True] | None = None
    group_enabled: bool | None = None
    gem: Annotated[int, Field(ge=1, le=12)] | None = None
    name: Name | None = None
    level: Annotated[int, Field(ge=1, le=40)] | None = None
    quality: Annotated[int, Field(ge=0, le=100)] | None = None
    enabled: bool | None = None
    remove: Literal[True] | None = None

    @model_validator(mode="after")
    def valid(self):
        updates = any(v is not None for v in (self.name, self.level, self.quality, self.enabled))
        if (updates and self.remove) or (self.gem is not None) != bool(updates or self.remove):
            raise ValueError("Specify a gem position with changes or remove.")
        if self.gem is None and not self.main and self.group_enabled is None:
            raise ValueError("No skill change.")
        return self


class Inputs(Operation):
    enemyIsBoss: Literal["None", "Boss", "Pinnacle", "Uber"] | None = None
    enemyLevel: Annotated[int, Field(ge=1, le=85)] | None = None
    conditionEnemyShocked: bool | None = None
    conditionShockEffect: Annotated[int, Field(ge=0, le=100)] | None = None
    conditionEnemyElectrocuted: bool | None = None
    conditionEnemyRareOrUnique: bool | None = None
    bannerPlanted: bool | None = None
    multiplierRage: Annotated[int, Field(ge=0, le=999)] | None = None
    usePowerCharges: bool | None = None
    useFrenzyCharges: bool | None = None
    useEnduranceCharges: bool | None = None
    overridePowerCharges: Annotated[int, Field(ge=0, le=99)] | None = None
    overrideFrenzyCharges: Annotated[int, Field(ge=0, le=99)] | None = None
    overrideEnduranceCharges: Annotated[int, Field(ge=0, le=99)] | None = None


class Config(Operation):
    op: Literal["config"]
    values: Inputs

    @model_validator(mode="after")
    def valid(self):
        if not self.values.model_dump(exclude_none=True):
            raise ValueError("No config change.")
        return self


class Sets(Operation):
    op: Literal["sets"]
    tree: Index | None = None
    items: Index | None = None
    skills: Index | None = None
    config: Index | None = None


Change = Annotated[Tree | Equip | Skill | Config, Field(discriminator="op")]
Edit = Annotated[Tree | Equip | Skill | Config | Sets, Field(discriminator="op")]
