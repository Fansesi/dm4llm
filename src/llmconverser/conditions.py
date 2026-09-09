"""Declarative, DungeonMaster-evaluated conditions for TODO completion.

A condition is evaluated only by the DungeonMaster, never by the actors, so a
task can be verified against the actual world state instead of trusting the
LLM to "tick" it. A condition is one of:

* a combinator dict containing exactly one of::

      {"all": [<condition>, ...]}   every sub-condition must hold
      {"any": [<condition>, ...]}   at least one sub-condition must hold
      {"not": <condition>}          the sub-condition must not hold

* an atom dict naming a registered check plus its parameters::

      {"check": "<name>", ...parameters}

* a raw callable that takes the DungeonMaster and returns a bool.

Registered checks (all operate on world state reachable from the DM):

  item_state         item is in a desired persistent state, e.g.
                     {"check": "item_state", "item_id": "item_heat_engine",
                      "functional": True}  -- any ItemState bool field may be set
  carries            a named actor is carrying an item
  room_contains      a room currently holds an item
  actor_at           a named actor is standing in a given room
  same_room          several named actors are all in the same room
  affinity_at_least  a named actor's affinity is at least a given value
"""

from collections.abc import Callable

from llmconverser.structures import ItemState

#: Fields on ItemState that an item_state check may constrain.
ITEM_STATE_FIELDS = frozenset(ItemState.model_fields)


def _resolve(dm, actor: str):
    return dm.resolve_actor(actor)


def _item_state(dm, **params) -> bool:
    """Check that an item is in the desired persistent state."""
    item_id = params.get("item_id")
    if not isinstance(item_id, str) or not item_id:
        raise ValueError("item_state check requires an 'item_id' string.")

    state = dm.item_state(item_id)
    for field_name, expected in params.items():
        if field_name == "item_id":
            continue
        if field_name not in ITEM_STATE_FIELDS:
            raise ValueError(
                f"Unknown item_state field '{field_name}'. "
                f"Valid fields: {sorted(ITEM_STATE_FIELDS)}."
            )
        if getattr(state, field_name) != expected:
            return False
    return True


def _carries(dm, *, actor: str, item_id: str) -> bool:
    """Check that a named actor is carrying an item."""
    target = _resolve(dm, actor)
    return target is not None and target.inventory.get(item_id) is not None


def _room_contains(dm, *, room_id: str, item_id: str) -> bool:
    """Check that a room currently holds an item."""
    coord = dm.map.coord_of(room_id)
    if coord is None:
        return False
    room = dm.map.get_room(*coord)
    return room is not None and any(
        present.id == item_id for present in room.includes
    )


def _actor_at(dm, *, actor: str, room_id: str) -> bool:
    """Check that a named actor is standing in a given room."""
    target = _resolve(dm, actor)
    if target is None:
        return False
    coord = dm.map.coord_of(room_id)
    return coord is not None and coord == target.location


def _same_room(dm, *, actors: list[str]) -> bool:
    """Check that all named actors are in the same room."""
    resolved = [_resolve(dm, name) for name in actors]
    if any(target is None for target in resolved):
        return False
    locations = {target.location for target in resolved}
    return len(locations) == 1


def _affinity_at_least(dm, *, actor: str, min: int) -> bool:
    """Check that a named actor's affinity is at least a given value."""
    target = _resolve(dm, actor)
    return target is not None and target.affinity >= min


#: Registry of named checks: name -> evaluator(dm, **params) -> bool.
CHECK_REGISTRY: dict[str, Callable[..., bool]] = {
    "item_state": _item_state,
    "carries": _carries,
    "room_contains": _room_contains,
    "actor_at": _actor_at,
    "same_room": _same_room,
    "affinity_at_least": _affinity_at_least,
}


def _raise_invalid(condition) -> None:
    raise ValueError(
        "Condition must be a combinator ({'all'|'any'|'not'}), a registered "
        f"check dict, or a callable. Got: {condition!r}"
    )


def evaluate(condition, dm) -> bool:
    """Evaluate a condition against the current world state."""
    if callable(condition):
        return bool(condition(dm))

    if not isinstance(condition, dict):
        raise TypeError(
            "A condition must be a dict, a callable, or a registered check "
            f"reference. Got: {type(condition).__name__}"
        )

    keys = set(condition)
    if "all" in keys or "any" in keys or "not" in keys:
        if keys == {"all"}:
            return all(evaluate(sub, dm) for sub in condition["all"])
        if keys == {"any"}:
            return any(evaluate(sub, dm) for sub in condition["any"])
        if keys == {"not"}:
            return not evaluate(condition["not"], dm)
        raise ValueError(
            f"A combinator condition may only have one of all/any/not: "
            f"{condition!r}"
        )

    check = condition.get("check")
    func = CHECK_REGISTRY.get(check)
    if func is None:
        raise ValueError(
            f"Unknown condition check '{check}'. "
            f"Registered checks: {sorted(CHECK_REGISTRY)}"
        )
    params = {key: value for key, value in condition.items() if key != "check"}
    return bool(func(dm, **params))


def validate(condition) -> None:
    """Raise ValueError if the condition is not well-formed and supported."""
    if callable(condition):
        return

    if not isinstance(condition, dict):
        _raise_invalid(condition)

    keys = set(condition)
    if "all" in keys or "any" in keys or "not" in keys:
        if keys == {"all"}:
            _ensure_list(condition, "all")
            for sub in condition["all"]:
                validate(sub)
            return
        if keys == {"any"}:
            _ensure_list(condition, "any")
            for sub in condition["any"]:
                validate(sub)
            return
        if keys == {"not"}:
            validate(condition["not"])
            return
        _raise_invalid(condition)

    check = condition.get("check")
    if check not in CHECK_REGISTRY:
        raise ValueError(
            f"Unknown condition check '{check}'. "
            f"Registered checks: {sorted(CHECK_REGISTRY)}"
        )

    if check == "item_state":
        item_id = condition.get("item_id")
        if not isinstance(item_id, str) or not item_id:
            raise ValueError("item_state check requires an 'item_id' string.")
        for key in keys - {"check", "item_id"}:
            if key not in ITEM_STATE_FIELDS:
                raise ValueError(
                    f"Unknown item_state field '{key}'. "
                    f"Valid fields: {sorted(ITEM_STATE_FIELDS)}"
                )


def _ensure_list(condition: dict, key: str) -> None:
    if not isinstance(condition.get(key), list):
        raise ValueError(
            f"Combinator '{key}' must map to a list of conditions."
        )
