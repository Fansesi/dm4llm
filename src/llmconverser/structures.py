from dataclasses import field
from enum import IntFlag, auto
from pathlib import Path

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    field_serializer,
    field_validator,
)

from llmconverser.objectives import Condition, evaluate


class Skills(BaseModel):
    strength: int = 10
    dexterity: int = 10
    constitution: int = 10
    intelligence: int = 10
    wisdom: int = 10
    charisma: int = 10


class Action(IntFlag):
    # NOTE(burak): json serialized version requires integer values.
    # E.g. TURN_ON = 1, TURN_OFF = 2, USE = 4, FIX = 8...
    # Lifecycle / State
    TURN_ON = auto()
    TURN_OFF = auto()
    USE = auto()
    FIX = auto()
    SABOTAGE = auto()

    # Inventory Management
    TAKE = auto()
    DROP = auto()

    # Inspection & Information
    INSPECT = auto()
    READ = auto()

    # Container / Access
    OPEN = auto()
    CLOSE = auto()
    UNLOCK = auto()


class Event(BaseModel):
    desc: str


class ActionInfo(BaseModel):
    """Higher level Action class for holding Condition, duration and additional
    information logic."""

    model_config = ConfigDict(frozen=True)

    action: Action
    duration: int = field(default=1)
    condition: Condition | None = None
    # Extra information revealed whenever the action succeeds while the
    # Condition (if any) holds.
    additional: str = ""
    # Optional text returned when the action is refused because the Condition
    # does not hold; when unset the refusal is explained from the Condition.
    failure_message: str | None = None

    # So that we don't write 1,2,4,8 etc. and write "action": "FIX"
    @field_validator("action", mode="before")
    @classmethod
    def _accept_action_name(cls, value):
        if isinstance(value, str):
            try:
                return Action[value.strip().upper()]
            except KeyError as exc:
                raise ValueError(f"unknown action '{value}'") from exc
        return value

class Item(BaseModel):
    """Item with id, short desc, weight and allowed actions."""

    model_config = ConfigDict(frozen=True)

    id: str
    desc: str
    weight: float  # in kilograms
    actions: list[ActionInfo] = field(default_factory=list)

    @property
    def name(self):
        """Construct name from given id."""
        if self.id.startswith("room_"):
            name = self.id[5:]
        else:
            name = self.id

        name = " ".join(n.capitalize() for n in name.split("_"))
        return name

    def matching_actions(self, action: Action) -> list[ActionInfo]:
        """ActionInfo entries on this item that declare the given action.

        An item only supports the actions it declares, so an empty result means
        the action is not available on this item at all.
        """
        return [info for info in self.actions if info.action & action]

    def satisfied_actions(self, action: Action, dm) -> list[ActionInfo]:
        """Declared entries for an action whose Condition currently holds.

        Entries without a Condition are always satisfied. An empty result for a
        declared action means its prerequisites are not met right now.
        """
        return [
            info
            for info in self.matching_actions(action)
            if info.condition is None or evaluate(info.condition, dm)
        ]


class Inventory(BaseModel):
    items: dict[str, Item] = field(default_factory=dict)

    @property
    def weight(self) -> float:
        return sum(i.weight for i in self.items.values())

    def add(self, item: Item):
        self.items[item.id] = item

    def remove(self, item: Item | str):
        if isinstance(item, Item):
            item = item.id
        self.items.pop(item)

    def get(self, item: Item | str):
        if isinstance(item, Item):
            item = item.id
        return self.items.get(item)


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


class Room(BaseModel):
    id: str
    includes: list[Item]
    grid: tuple[int, ...] = field(default_factory=tuple)

    @property
    def name(self):
        """Construct name from given id."""
        if self.id.startswith("room_"):
            name = self.id[5:]
        else:
            name = self.id

        name = " ".join(n.capitalize() for n in name.split("_"))
        return name + " Room"


class Map(BaseModel):
    rooms: dict[tuple[int, int], Room] = Field(default_factory=dict)

    @field_serializer("rooms")
    def serialize_rooms(
        self, rooms: dict[tuple[int, int], Room]
    ) -> dict[str, dict]:
        return {f"{x},{y}": room.model_dump() for (x, y), room in rooms.items()}

    @field_validator("rooms", mode="before")
    @classmethod
    def deserialize_rooms(cls, value: dict) -> dict[tuple[int, int], Room]:
        parsed = {}
        for key, room_data in value.items():
            if isinstance(key, str):
                x_str, y_str = key.split(",")
                parsed[(int(x_str), int(y_str))] = room_data
            else:
                parsed[key] = room_data
        return parsed

    def add_room(self, x: int, y: int, room: Room) -> None:
        """Assigns a room to the specified (x, y) coordinate."""
        self.rooms[(x, y)] = room

    def get_room(self, x: int, y: int) -> Room | None:
        """Retrieves a room at the specified coordinate. Returns None if the cell is empty."""
        return self.rooms.get((x, y))

    def remove_room(self, x: int, y: int) -> None:
        """Removes a room from the grid if it exists."""
        self.rooms.pop((x, y), None)

    def coord_of(self, room_id: str) -> tuple[int, int] | None:
        """Returns the (x, y) coordinate of a room by its id, or None."""
        for (x, y), room in self.rooms.items():
            if room.id == room_id:
                return (x, y)
        return None

    def neighbors(self, x: int, y: int) -> list[tuple[int, int]]:
        """Coordinates of existing rooms orthogonally adjacent to (x, y)."""
        candidates = ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1))
        return [coord for coord in candidates if coord in self.rooms]


def initialize_map(map_file: str = "data/map.json"):
    return Map.model_validate_json(Path(map_file).read_text(encoding="utf-8"))
