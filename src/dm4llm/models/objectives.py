"""DM-evaluated rules (Condition) and the actor tasks (Todo) built from them.

This module depends only on ``primitives`` (plus pydantic), so both
``structures`` and ``dm`` can use it freely.

Condition
    A recursive pydantic model whose fields all default to None. Evaluation is
    an implicit AND: only the fields that are set are required, and evaluate()
    returns False as soon as one of them fails. A Condition with no field set is
    rejected at construction time.

    * combinator fields::

          all   every sub-condition must hold
          any   at least one sub-condition must hold
          not   the sub-condition must not hold   (field name: ``not_``)

    * one field per registered check (see below)
    * ``custom``: a last-resort callable(dm) -> bool

    Adding a new check is three edits here: a params model, a field on
    Condition, and an entry in ``_CHECK_EVALUATORS``. ``evaluate`` itself never
    changes because it dispatches on the field name.

Todo
    A task assigned to one actor. Its ``condition`` is verified by the
    DungeonMaster, never by the actor's LLM.

Registered checks:

  item_state         item is in a desired persistent state, e.g.
                     ItemStateCheck(item_id="item_heat_engine", functional=True)
  carries            a named actor is carrying an item
  room_contains      a room currently holds an item
  actor_at           a named actor is standing in a given room
  same_room          several named actors are all in the same room
  affinity_at_least  a named actor's affinity is at least a given value
  skills_at_least    a named actor's skills are at least the given values

``ItemStateCheck`` subclasses ``ItemState`` and ``SkillsAtLeastCheck`` subclasses
``Skills`` (both defined in ``primitives``). The constrained fields are inherited
from those models and relaxed to ``Optional[...] = None``, so an unset field means
"don't care" and only the fields actually provided are checked.

``describe_condition`` renders a Condition as prose; ``describe_unmet`` returns
only the requirements that currently fail, so callers can narrate to an actor
why an action was refused.
"""

from collections.abc import Callable
from enum import Enum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, create_model, model_validator

from dm4llm.models.primitives import (
    ITEM_STATE_FIELDS,
    SKILL_FIELDS,
    ItemState,
    Skills,
)

#: ItemState with every state field relaxed to Optional; None = "don't care".
_ItemStateCheckFields = create_model(
    "_ItemStateCheckFields",
    __base__=ItemState,
    **{name: (bool | None, None) for name in ITEM_STATE_FIELDS},
)


class ItemStateCheck(_ItemStateCheckFields):
    """Require an item's persistent state to match the fields that are set.

    Subclasses ``ItemState``: the constrained fields are inherited from it and
    relaxed to Optional, so an unset field means "don't care".
    """

    model_config = ConfigDict(extra="forbid")

    item_id: str

    @model_validator(mode="after")
    def _require_expected_field(self):
        if all(getattr(self, name) is None for name in ITEM_STATE_FIELDS):
            raise ValueError(
                "An item_state check needs at least one expected field "
                "(powered_on, open, locked, functional or used)."
            )
        return self


class CarriesCheck(BaseModel):
    """Require a named actor to be carrying an item."""

    model_config = ConfigDict(extra="forbid")

    actor: str
    item_id: str


class RoomContainsCheck(BaseModel):
    """Require a room to currently hold an item."""

    model_config = ConfigDict(extra="forbid")

    room_id: str
    item_id: str


class ActorAtCheck(BaseModel):
    """Require a named actor to be standing in a given room."""

    model_config = ConfigDict(extra="forbid")

    actor: str
    room_id: str


class SameRoomCheck(BaseModel):
    """Require several named actors to all be in the same room."""

    model_config = ConfigDict(extra="forbid")

    actors: list[str]


class AffinityAtLeastCheck(BaseModel):
    """Require a named actor's affinity to be at least a value."""

    model_config = ConfigDict(extra="forbid")

    actor: str
    minimum: int


class SayCheck(BaseModel):
    """Require an actor to say something specific."""

    model_config = ConfigDict(extra="forbid")

    actor: str
    saying: str


#: Skills with every skill field relaxed to Optional; None = "don't care".
_SkillsAtLeastCheckFields = create_model(
    "_SkillsAtLeastCheckFields",
    __base__=Skills,
    **{name: (int | None, None) for name in SKILL_FIELDS},
)


class SkillsAtLeastCheck(_SkillsAtLeastCheckFields):
    """Require a named actor's skills to be at least the set thresholds.

    Subclasses ``Skills``: the skill fields are inherited from it and relaxed to
    Optional, so an unset field means "don't care".
    """

    model_config = ConfigDict(extra="forbid")

    actor: str

    @model_validator(mode="after")
    def _require_skill(self):
        if all(getattr(self, name) is None for name in SKILL_FIELDS):
            raise ValueError(
                "A skills_at_least check needs at least one skill threshold."
            )
        return self


class Condition(BaseModel):
    """A recursive, DM-evaluated requirement. Unset (None) fields are ignored."""

    model_config = ConfigDict(
        extra="forbid",
        populate_by_name=True,
        arbitrary_types_allowed=True,
        frozen=True,
    )

    # Combinators
    all: list["Condition"] | None = None
    any: list["Condition"] | None = None
    not_: "Condition | None" = Field(default=None, alias="not")

    # Checks
    item_state: ItemStateCheck | None = None
    carries: CarriesCheck | None = None
    room_contains: RoomContainsCheck | None = None
    actor_at: ActorAtCheck | None = None
    same_room: SameRoomCheck | None = None
    affinity_at_least: AffinityAtLeastCheck | None = None
    skills_at_least: SkillsAtLeastCheck | None = None
    say: SayCheck | None = None

    # Escape hatch: a raw predicate over the DungeonMaster.
    custom: Callable[[Any], bool] | None = None

    @model_validator(mode="after")
    def _require_a_field(self):
        if all(getattr(self, name) is None for name in type(self).model_fields):
            raise ValueError("A Condition must set at least one field.")
        for name in ("all", "any"):
            value = getattr(self, name)
            if value is not None and len(value) == 0:
                raise ValueError(
                    f"The '{name}' combinator must not be an empty list."
                )
        return self


def _resolve(dm, actor: str):
    return dm.resolve_actor(actor)


def _check_item_state(params: ItemStateCheck, dm) -> bool:
    """Check that an item is in the desired persistent state."""
    state = dm.item_state(params.item_id)
    for name in ITEM_STATE_FIELDS:
        expected = getattr(params, name)
        if expected is not None and getattr(state, name) != expected:
            return False
    return True


def _check_carries(params: CarriesCheck, dm) -> bool:
    """Check that a named actor is carrying an item."""
    actor = _resolve(dm, params.actor)
    return actor is not None and actor.inventory.get(params.item_id) is not None


def _check_room_contains(params: RoomContainsCheck, dm) -> bool:
    """Check that a room currently holds an item."""
    coord = dm.map.coord_of(params.room_id)
    if coord is None:
        return False
    room = dm.map.get_room(*coord)
    return room is not None and any(
        present.id == params.item_id for present in room.includes
    )


def _check_actor_at(params: ActorAtCheck, dm) -> bool:
    """Check that a named actor is standing in a given room."""
    actor = _resolve(dm, params.actor)
    if actor is None:
        return False
    coord = dm.map.coord_of(params.room_id)
    return coord is not None and coord == actor.location


def _check_same_room(params: SameRoomCheck, dm) -> bool:
    """Check that all named actors are in the same room."""
    resolved = [_resolve(dm, name) for name in params.actors]
    if any(actor is None for actor in resolved):
        return False
    return len({actor.location for actor in resolved}) == 1


def _check_affinity_at_least(params: AffinityAtLeastCheck, dm) -> bool:
    """Check that a named actor's affinity is at least a given value."""
    actor = _resolve(dm, params.actor)
    return actor is not None and actor.affinity >= params.minimum


def _check_skills_at_least(params: SkillsAtLeastCheck, dm) -> bool:
    """Check that a named actor's skills are at least the set thresholds."""
    actor = _resolve(dm, params.actor)
    if actor is None:
        return False
    for name in SKILL_FIELDS:
        threshold = getattr(params, name)
        if threshold is not None and getattr(actor.skills, name) < threshold:
            return False
    return True


def _check_say(params: SayCheck, dm) -> bool:
    """Check if an actor produces a particular dialogue."""
    for record in dm.transcript:
        if (
            params.actor == record["speaker"]
            and params.saying in record["dialogue"]
        ):
            return True

    return False


#: Condition field name -> evaluator(params_model, dm) -> bool.
_CHECK_EVALUATORS: dict[str, Callable[[Any, Any], bool]] = {
    "item_state": _check_item_state,
    "carries": _check_carries,
    "room_contains": _check_room_contains,
    "actor_at": _check_actor_at,
    "same_room": _check_same_room,
    "affinity_at_least": _check_affinity_at_least,
    "skills_at_least": _check_skills_at_least,
    "say": _check_say,
}


def evaluate(condition: Condition, dm) -> bool:
    """Evaluate a Condition against the current world state (implicit AND)."""
    for name in type(condition).model_fields:
        value = getattr(condition, name)
        if value is None:
            continue
        if name == "all":
            if not all(evaluate(sub, dm) for sub in value):
                return False
        elif name == "any":
            if not any(evaluate(sub, dm) for sub in value):
                return False
        elif name == "not_":
            if evaluate(value, dm):
                return False
        elif name == "custom":
            if not value(dm):
                return False
        elif not _CHECK_EVALUATORS[name](value, dm):
            return False
    return True


# --- Human-readable Condition explanations ---------------------------------


def _describe_item_state(params: ItemStateCheck, dm) -> tuple[str, str | None]:
    state = dm.item_state(params.item_id)
    labels = {
        "powered_on": ("powered on", "powered off"),
        "open": ("open", "closed"),
        "locked": ("locked", "unlocked"),
        "functional": ("in working order", "broken"),
        "used": ("already used", "still unused"),
    }
    wanted: list[str] = []
    current: list[str] = []
    for name in ITEM_STATE_FIELDS:
        expected = getattr(params, name)
        if expected is None:
            continue
        yes, no = labels[name]
        wanted.append(yes if expected else no)
        current.append(yes if getattr(state, name) else no)
    requirement = f"the item {params.item_id} must be " + " and ".join(wanted)
    return requirement, "it is currently " + " and ".join(current)


def _describe_carries(params: CarriesCheck, dm) -> tuple[str, str | None]:
    requirement = f"{params.actor} must be carrying '{params.item_id}'"
    actor = _resolve(dm, params.actor)
    if actor is None:
        return requirement, None
    carried = actor.inventory.get(params.item_id) is not None
    return requirement, "it is" if carried else "it is not"


def _describe_room_contains(
    params: RoomContainsCheck, dm
) -> tuple[str, str | None]:
    requirement = f"room '{params.room_id}' must contain '{params.item_id}'"
    coord = dm.map.coord_of(params.room_id)
    room = dm.map.get_room(*coord) if coord is not None else None
    if room is None:
        return requirement, None
    present = any(item.id == params.item_id for item in room.includes)
    return requirement, "it does" if present else "it does not"


def _describe_actor_at(params: ActorAtCheck, dm) -> tuple[str, str | None]:
    requirement = f"{params.actor} must be in room '{params.room_id}'"
    actor = _resolve(dm, params.actor)
    if actor is None:
        return requirement, None
    coord = dm.map.coord_of(params.room_id)
    return (
        requirement,
        "they are" if coord == actor.location else "they are not",
    )


def _describe_same_room(params: SameRoomCheck, dm) -> tuple[str, str | None]:
    joined = " and ".join(params.actors)
    requirement = f"{joined} must all be in the same room"
    resolved = [_resolve(dm, name) for name in params.actors]
    if any(actor is None for actor in resolved):
        return requirement, None
    together = len({actor.location for actor in resolved}) == 1
    return requirement, "they are together" if together else "they are apart"


def _describe_affinity_at_least(
    params: AffinityAtLeastCheck, dm
) -> tuple[str, str | None]:
    requirement = (
        f"{params.actor} must have an affinity of at least {params.minimum}"
    )
    actor = _resolve(dm, params.actor)
    if actor is None:
        return requirement, None
    return requirement, f"it is {actor.affinity}"


def _describe_skills_at_least(
    params: SkillsAtLeastCheck, dm
) -> tuple[str, str | None]:
    wanted = [
        f"{name} >= {getattr(params, name)}"
        for name in SKILL_FIELDS
        if getattr(params, name) is not None
    ]
    requirement = f"{params.actor} must have " + ", ".join(wanted)
    actor = _resolve(dm, params.actor)
    if actor is None:
        return requirement, None
    current = ", ".join(
        f"{name} {getattr(actor.skills, name)}"
        for name in SKILL_FIELDS
        if getattr(params, name) is not None
    )
    return requirement, f"their skills are {current}"


def _describe_hidden():
    return ("Requirements for this condition is hidden to you.", "")


#: Condition field name -> (params, dm) -> (requirement, current) prose.
_CHECK_DESCRIBERS: dict[str, Callable[[Any, Any], tuple[str, str | None]]] = {
    "item_state": _describe_item_state,
    "carries": _describe_carries,
    "room_contains": _describe_room_contains,
    "actor_at": _describe_actor_at,
    "same_room": _describe_same_room,
    "affinity_at_least": _describe_affinity_at_least,
    "skills_at_least": _describe_skills_at_least,
    "say": _describe_hidden,
}


def describe_condition(condition: Condition, dm) -> str:
    """Neutral prose describing what a Condition requires, in any state."""
    parts: list[str] = []
    for name in type(condition).model_fields:
        value = getattr(condition, name)
        if value is None:
            continue
        if name == "all":
            parts.append(
                "all of: "
                + "; ".join(describe_condition(sub, dm) for sub in value)
            )
        elif name == "any":
            parts.append(
                "at least one of: "
                + "; ".join(describe_condition(sub, dm) for sub in value)
            )
        elif name == "not_":
            parts.append(
                "it must not be the case that " + describe_condition(value, dm)
            )
        elif name == "custom":
            parts.append("a special requirement must be met")
        else:
            requirement, _ = _CHECK_DESCRIBERS[name](value, dm)
            parts.append(requirement)
    return " and ".join(parts)


def describe_unmet(condition: Condition, dm) -> list[str]:
    """Human-readable reasons a Condition is not currently satisfied.

    Returns an empty list when the Condition holds. Only the failing parts are
    reported, so an implicit AND lists exactly the requirements still missing.
    """
    reasons: list[str] = []
    for name in type(condition).model_fields:
        value = getattr(condition, name)
        if value is None:
            continue
        if name == "all":
            for sub in value:
                reasons.extend(describe_unmet(sub, dm))
        elif name == "any":
            if not any(evaluate(sub, dm) for sub in value):
                options = "; ".join(
                    describe_condition(sub, dm) for sub in value
                )
                reasons.append(f"at least one of these must hold: {options}")
        elif name == "not_":
            if evaluate(value, dm):
                reasons.append(
                    "it must not be the case that "
                    + describe_condition(value, dm)
                )
        elif name == "custom":
            if not value(dm):
                reasons.append("a special requirement is not met")
        elif not _CHECK_EVALUATORS[name](value, dm):
            requirement, current = _CHECK_DESCRIBERS[name](value, dm)
            if current:
                reasons.append(f"{requirement} ({current})")
            else:
                reasons.append(requirement)
    return reasons


class TodoStatus(str, Enum):
    """Lifecycle of an actor-assigned task.

    Transitions are made only by the DungeonMaster after it verifies a task's
    ending condition; the LLM controlling the assigned actor can never set it.
    """

    OPEN = "open"
    DONE = "done"


class Todo(BaseModel):
    """A task assigned to one or more actors, verified by the DungeonMaster.

    The actor may inspect the task but can never mark it complete. Completion
    is decided by the DungeonMaster once ``condition`` holds.
    """

    id: str
    title: str
    description: str = ""
    assigned_to: list[str]
    required: bool = True
    condition: Condition
    status: TodoStatus = TodoStatus.OPEN
    completed_at_round: int | None = None
