"""Bounded deterministic rotation input. All effects are local to the detached simulation."""

from typing import Annotated, Literal

from pydantic import Field, model_validator

from .analysis import Combat, ReportBuild
from .models import Index, Name, Operation
from .weapon_tree import Plan

Key = Annotated[str, Field(pattern=r"^[A-Za-z][A-Za-z0-9_]{0,47}$")]
Amount = Annotated[int, Field(ge=1, le=100000)]
Seconds = Annotated[float, Field(ge=0.001, le=600, allow_inf_nan=False)]
Nonnegative = Annotated[float, Field(ge=0, le=1e7, allow_inf_nan=False)]
Counts = Annotated[dict[Key, Amount], Field(max_length=12)]
Policy = Literal["wait", "skip", "stop"]
Disabled = Annotated[list[Index], Field(max_length=8)]


class Pool(Operation):
    """Custom counter. The whole stack refreshes its expiry on gain."""

    cap: Amount
    duration: Seconds | None = None


class Condition(Operation):
    """First matching pre-use state supplies native PoB inputs and optional extra spend."""

    when: Counts = Field(min_length=1)
    combat: Combat | None = None
    disabled_groups: Disabled | None = None
    spend: Counts = Field(default_factory=dict)


class Ability(Operation):
    """One completed action, with optional post-use gains. DPS refreshes one persistent effect."""

    build: ReportBuild
    mode: Literal["burst", "hit", "utility", "dps", "dot"]
    secondary: bool = Field(False, description="Only activated by an explicit trigger, never a button.")
    free: bool = Field(False, description="Assume no cost for a secondary if PoB omits costs.")
    max_active: Annotated[int, Field(ge=1, le=16)] = 1
    disabled_groups: Disabled = Field(default_factory=list)
    use_time: Seconds | None = None
    strike_times: (
        Annotated[
            list[Annotated[float, Field(gt=0, le=1, allow_inf_nan=False)]],
            Field(min_length=1, max_length=256),
        ]
        | None
    ) = Field(
        None,
        description="Burst strike offsets as increasing fractions of use time. Group simultaneous hits together.",
    )
    strike_weights: (
        Annotated[
            list[Annotated[float, Field(gt=0, le=1e6, allow_inf_nan=False)]],
            Field(min_length=1, max_length=256),
        ]
        | None
    ) = Field(
        None, description="Relative strike damage, normalized to PoB's total. Requires strike_times."
    )
    cooldown: Annotated[float, Field(ge=0, le=600, allow_inf_nan=False)] | None = None
    duration: Seconds | None = None
    contact: Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)] | None = None
    requires: Counts = Field(default_factory=dict)
    spend: Counts = Field(default_factory=dict)
    gain: Counts = Field(default_factory=dict)
    life_gain: Nonnegative = 0
    mana_gain: Nonnegative = 0
    conditions: Annotated[list[Condition], Field(max_length=4)] = Field(default_factory=list)

    @model_validator(mode="after")
    def valid(self):
        if self.strike_times and (
            self.mode != "burst" or sorted(set(self.strike_times)) != self.strike_times
        ):
            raise ValueError("Only bursts accept strictly increasing strike_times.")
        if self.strike_weights and len(self.strike_weights) != len(self.strike_times or []):
            raise ValueError("Provide one strike weight per explicit strike time.")
        if not (self.build.group or self.build.skill):
            raise ValueError("Select the skill or group of every rotation action.")
        if self.mode not in ("dps", "dot") and (self.duration is not None or self.contact is not None):
            raise ValueError("Only persistent DPS accepts duration or a contact fraction.")
        if self.secondary:
            if self.mode == "burst" or self.use_time is not None:
                raise ValueError("Secondary effects have no manual burst or animation.")
        elif self.free or self.mode == "dot":
            raise ValueError("free and dot are only available for secondary effects.")
        if self.max_active != 1 and not (self.secondary and self.mode in ("dps", "dot")):
            raise ValueError("Only secondary persistent effects support simultaneous instances.")
        return self


class Extension(Operation):
    """Increase a running primary's expiry by fractions of its original duration."""

    target: Key
    fraction: Annotated[float, Field(gt=0, le=10, allow_inf_nan=False)]
    max_extra: Annotated[float, Field(gt=0, le=10, allow_inf_nan=False)]


class Trigger(Operation):
    """One explicit opportunity stream. Times are seconds, chance is per eligible opportunity."""

    event: Literal["finish", "during", "strike", "tick", "expire", "at"]
    source: Key | None = None
    times: (
        Annotated[
            list[Annotated[float, Field(ge=0, le=600, allow_inf_nan=False)]],
            Field(min_length=1, max_length=256),
        ]
        | None
    ) = None
    attempts: Annotated[int, Field(ge=1, le=128)] | None = None
    interval: Seconds | None = None
    effect: Key | None = None
    extend: Extension | None = None
    gain: Counts = Field(default_factory=dict)
    life_gain: Nonnegative = 0
    mana_gain: Nonnegative = 0
    requires: Counts = Field(default_factory=dict)
    while_active: Key | None = None
    every: Annotated[int, Field(ge=1, le=10000)] = 1
    chance: Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)] = 1
    cooldown: Annotated[float, Field(ge=0, le=600, allow_inf_nan=False)] = 0
    delay: Annotated[float, Field(ge=0, le=600, allow_inf_nan=False)] = 0

    @model_validator(mode="after")
    def valid(self):
        if (self.event == "at") != (self.times is not None) or (self.event == "at") == bool(
            self.source
        ):
            raise ValueError("Use times only for at, and source for every other event.")
        if self.times and self.times != sorted(self.times):
            raise ValueError("Event times must be chronological.")
        if (self.event == "during") != (self.attempts is not None):
            raise ValueError("Specify equally spaced attempts only for during.")
        if (self.event == "tick") != (self.interval is not None):
            raise ValueError("Specify interval only for tick.")
        if not (self.effect or self.extend or self.gain or self.life_gain or self.mana_gain):
            raise ValueError("Trigger needs an effect, extension or resource gain.")
        return self


class Pause(Operation):
    wait: Seconds


class Use(Operation):
    action: Key
    on_block: Policy | None = None


Sequence = Annotated[list[Key | Use | Pause], Field(max_length=32)]


class Script(Operation):
    name: Name
    opening: Sequence = Field(default_factory=list)
    loop: Sequence = Field(default_factory=list)
    on_block: Policy = "wait"
    initial: Counts = Field(default_factory=dict)
    life: Nonnegative | None = None
    mana: Nonnegative | None = None

    @model_validator(mode="after")
    def valid(self):
        if not any(not isinstance(s, Pause) for s in self.opening + self.loop):
            raise ValueError("Each rotation needs at least one ability.")
        return self


class Support(Operation):
    group: Index
    gem: Annotated[int, Field(ge=2, le=12)]
    name: Name


class Alternative(Operation):
    """A previously checked weapon-tree plan or linked support replacements."""

    name: Name
    tree_plan: Plan | None = None
    supports: Annotated[list[Support], Field(min_length=1, max_length=8)] | None = None

    @model_validator(mode="after")
    def valid(self):
        if bool(self.supports) == bool(self.tree_plan):
            raise ValueError("Choose one tree plan or one support package per alternative.")
        if self.supports and len({(s.group, s.gem) for s in self.supports}) != len(self.supports):
            raise ValueError("Duplicate support socket.")
        return self
