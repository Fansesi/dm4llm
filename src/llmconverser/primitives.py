"""Dependency-free world primitives shared by the data models and the rules.

This is the bottom-most leaf of the project: it imports nothing but pydantic, so
both ``structures`` (world data) and ``objectives`` (DM-evaluated rules) may
depend on it without creating a cycle. The rule checks in ``objectives`` subclass
these models, so each field is defined in exactly one place.

``SKILL_FIELDS`` and ``ITEM_STATE_FIELDS`` are the canonical, ordered field-name
tuples derived from the models. The evaluators, describers and validators in
``objectives`` iterate them so they never hard-code the field names.
"""

from pydantic import BaseModel


class Skills(BaseModel):
    strength: int = 10
    dexterity: int = 10
    constitution: int = 10
    intelligence: int = 10
    wisdom: int = 10
    charisma: int = 10


class ItemState(BaseModel):
    """Mutable, persistent state of a single item in the world.

    Kept separately from Item (keyed by item id on the DungeonMaster) because
    Item objects are copied around as they change hands between rooms and
    inventories, so storing mutable state on the Item itself would be fragile.
    """

    powered_on: bool = False
    open: bool = False
    locked: bool = False
    functional: bool = True
    used: bool = False


#: Canonical, ordered skill fields (single source of truth for the rules).
SKILL_FIELDS: tuple[str, ...] = tuple(Skills.model_fields)

#: Canonical, ordered item-state fields (single source of truth for the rules).
ITEM_STATE_FIELDS: tuple[str, ...] = tuple(ItemState.model_fields)
