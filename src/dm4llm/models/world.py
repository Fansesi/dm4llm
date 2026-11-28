from dataclasses import field
from enum import IntFlag, auto
from pathlib import Path

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    field_serializer,
    field_validator,
    model_validator,
)

from dm4llm.models.objectives import Condition, Todo, evaluate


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

    # Concealment / Performance
    HIDE = auto()
    PLAY = auto()


class Event(BaseModel):
    """A planned Event.

    Args:
        name (str): name/id of the event.
        desc (str): description of the event, to be provided to actors *as-is*.
        condition (Condition | None, optional): condition for this event to
        happen. conflicts with at_day/at_round. Defaults to None.
        at_round (int | None, optional): specified round for the event to
            happen. Defaults to None.
        at_day (int | None, optional): specified day for the event to happen.
            If none, will make the event every day. Defaults to None.
        actor (str | None, optional): actor to show this event to. If None, all
            actors see this. Defaults to None.
        new_todos (list[Todo] | None, optional): create new todos once the event
            time/condition is satisfied. Defaults to None.
        only_once (bool, optional): show the event only once when the specified
            time/condition is satisfied. Defaults to True.
        show_until_condition (Condition | None, optional): show this event at
            each turn until the given condition evaluates to true. Defaults to
            None.
    """

    name: str
    desc: str
    condition: Condition | None = None
    at_round: int | None = None
    at_day: int | None = None
    actor: str | None = None
    new_todos: list[Todo] | None = None
    only_once: bool = True
    show_until_condition: Condition | None = None

    @model_validator(mode="after")
    def _check_trigger(self):
        if self.condition is not None and (
            self.at_day is not None or self.at_round is not None
        ):
            raise ValueError(
                "An event cannot use condition together with at_day or "
                "at_round."
            )
        return self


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
    """Item with id, short desc, weight, room-relative position and actions.

    ``location`` is an optional fine-grid cell offset from the room's
    bottom-left corner. It is only meaningful while the item is in a room.
    """

    model_config = ConfigDict(frozen=True)

    id: str
    desc: str
    weight: float  # in kilograms
    location: tuple[int, int] | None = None
    actions: list[ActionInfo] = field(default_factory=list)

    @field_validator("location")
    @classmethod
    def _check_location_nonnegative(cls, value):
        if value is not None and (value[0] < 0 or value[1] < 0):
            raise ValueError("item location offsets must be nonnegative.")
        return value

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


class Room(BaseModel):
    id: str
    includes: list[Item]
    grid: tuple[int, ...] = Field(default_factory=tuple)
    # Door distance in fine cells from each edge's clockwise starting corner:
    # left (from bottom-left), top (from top-left), right (from top-right),
    # bottom (from bottom-right). -1 means the edge has no door.
    doors: tuple[int, int, int, int] = (-1, -1, -1, -1)

    @model_validator(mode="after")
    def _check_doors(self):
        if len(self.grid) < 2:
            return self
        width, height = self.grid[0], self.grid[1]
        limits = (height, width, height, width)
        for side, distance, edge in zip(
            ("left", "top", "right", "bottom"), self.doors, limits
        ):
            if distance != -1 and not 0 <= distance < edge:
                raise ValueError(
                    f"{self.id}: {side} door at {distance} is outside its "
                    f"{edge}-cell edge."
                )
        return self

    @model_validator(mode="after")
    def _check_item_locations(self):
        if len(self.grid) < 2:
            return self
        width, height = self.grid[0], self.grid[1]
        for item in self.includes:
            if item.location is not None and (
                item.location[0] >= width or item.location[1] >= height
            ):
                raise ValueError(
                    f"{item.id}: location {item.location} is outside "
                    f"the {width}x{height} grid of {self.id}."
                )
        return self

    @property
    def name(self):
        """Construct name from given id."""
        if self.id.startswith("room_"):
            name = self.id[5:]
        else:
            name = self.id

        name = " ".join(n.capitalize() for n in name.split("_"))
        return name + " Room"


#: Dimensions of the C renderer's carve grid (`GRID_COLS`/`GRID_ROWS`).
CARVE_GRID_COLS = 20
CARVE_GRID_ROWS = 20


class _Potentials:
    """Weighted union-find over difference constraints.

    ``merge(x, y, diff)`` records ``value[y] - value[x] == diff`` and returns
    ``False`` when that contradicts an existing constraint. ``find`` returns the
    component root plus ``value[node] - value[root]``.
    """

    def __init__(self) -> None:
        self._parent: dict = {}
        self._delta: dict = {}

    def add(self, node) -> None:
        self._parent.setdefault(node, node)
        self._delta.setdefault(node, 0)

    def find(self, node):
        self.add(node)
        offset = 0
        while self._parent[node] != node:
            offset += self._delta[node]
            node = self._parent[node]
        return node, offset

    def merge(self, x, y, diff: int) -> bool:
        self.add(x)
        self.add(y)
        root_x, off_x = self.find(x)
        root_y, off_y = self.find(y)
        if root_x == root_y:
            return (off_y - off_x) == diff
        self._parent[root_x] = root_y
        self._delta[root_x] = off_y - off_x - diff
        return True


def _solve_axis(nodes, edges, sizes) -> tuple[dict, list[str]]:
    """Solve ``value[b] - value[a] == diff``; return positions and conflicts.

    Disconnected components are placed side by side along the axis so they
    cannot overlap. Positions are normalized so the minimum value is 0.
    """
    uf = _Potentials()
    for node in nodes:
        uf.add(node)

    conflicts: list[str] = []
    for a, b, diff, label in edges:
        if not uf.merge(a, b, diff):
            conflicts.append(label)

    groups: dict = {}
    for node in nodes:
        root, offset = uf.find(node)
        groups.setdefault(root, []).append((node, offset))

    positions: dict = {}
    cursor = 0
    for members in sorted(
        groups.values(), key=lambda m: min(offset for _, offset in m)
    ):
        shift = cursor - min(offset for _, offset in members)
        for node, offset in members:
            positions[node] = offset + shift
        cursor = max(positions[node] + sizes[node] for node, _ in members)
    return positions, conflicts


def _raise_on_overlap(layout) -> None:
    items = list(layout.items())
    for i in range(len(items)):
        for j in range(i + 1, len(items)):
            (coord_a, (ax, ay, aw, ah)) = items[i]
            (coord_b, (bx, by, bw, bh)) = items[j]
            if ax < bx + bw and bx < ax + aw and ay < by + bh and by < ay + ah:
                raise ValueError(
                    f"Rooms at {coord_a} and {coord_b} overlap in the layout."
                )


class Map(BaseModel):
    rooms: dict[tuple[int, int], Room] = Field(default_factory=dict)

    @classmethod
    def load(cls, path: str | Path = "data/map.json") -> "Map":
        """Read a map from its JSON file."""
        return cls.model_validate_json(Path(path).read_text(encoding="utf-8"))

    @property
    def layout(self) -> dict[tuple[int, int], tuple[int, int, int, int]]:
        """Fine (x, y, w, h) per coarse (x, y), in C grid coordinates.

        Rooms keep the exact size from their ``grid``; adjacencies supply the
        offsets and door distances align the openings. See ``layout_warnings``
        for door pairs that could not be aligned (they render as walls).
        """
        return self._compute_layout()[0]

    @property
    def layout_warnings(self) -> list[str]:
        """Door pairs whose alignment contradicts the surrounding layout."""
        return self._compute_layout()[1]

    def _compute_layout(
        self,
    ) -> tuple[dict[tuple[int, int], tuple[int, int, int, int]], list[str]]:
        coords = list(self.rooms)
        if not coords:
            return {}, []

        for coord in coords:
            if len(self.rooms[coord].grid) < 2:
                raise ValueError(
                    f"Room {self.rooms[coord].id!r} at {coord} has no "
                    "grid=(w, h) to size it."
                )
        sizes = {
            coord: (self.rooms[coord].grid[0], self.rooms[coord].grid[1])
            for coord in coords
        }

        # Coarse +y is up. Contiguity first, then door alignment, row-major.
        x_edges: list = []
        y_edges: list = []
        for x, y in coords:
            if (x + 1, y) in self.rooms:
                x_edges.append(
                    (
                        (x, y),
                        (x + 1, y),
                        sizes[(x, y)][0],
                        f"contiguity ({x},{y}) -> ({x + 1},{y})",
                    )
                )
        for x, y in coords:
            if (x, y + 1) in self.rooms:
                y_edges.append(
                    (
                        (x, y),
                        (x, y + 1),
                        sizes[(x, y)][1],
                        f"contiguity ({x},{y}) -> ({x},{y + 1})",
                    )
                )

        for x, y in sorted(coords, key=lambda coord: (coord[1], coord[0])):
            here = self.rooms[(x, y)]
            right = self.rooms.get((x + 1, y))
            if (
                right is not None
                and here.doors[2] != -1
                and right.doors[0] != -1
            ):
                y_edges.append(
                    (
                        (x, y),
                        (x + 1, y),
                        sizes[(x, y)][1] - 1 - here.doors[2] - right.doors[0],
                        f"door ({x},{y}) right <-> ({x + 1},{y}) left",
                    )
                )
            above = self.rooms.get((x, y + 1))
            if (
                above is not None
                and here.doors[1] != -1
                and above.doors[3] != -1
            ):
                x_edges.append(
                    (
                        (x, y),
                        (x, y + 1),
                        here.doors[1]
                        - sizes[(x, y + 1)][0]
                        + 1
                        + above.doors[3],
                        f"door ({x},{y}) top <-> ({x},{y + 1}) bottom",
                    )
                )

        x_pos, x_conflicts = _solve_axis(
            coords, x_edges, {coord: sizes[coord][0] for coord in coords}
        )
        y_pos, y_conflicts = _solve_axis(
            coords, y_edges, {coord: sizes[coord][1] for coord in coords}
        )
        warnings = x_conflicts + y_conflicts

        min_x = min(x_pos.values())
        min_y = min(y_pos.values())
        width = max(x_pos[c] + sizes[c][0] for c in coords) - min_x
        height = max(y_pos[c] + sizes[c][1] for c in coords) - min_y
        if width > CARVE_GRID_COLS or height > CARVE_GRID_ROWS:
            raise ValueError(
                f"Layout is {width}x{height}, larger than the "
                f"{CARVE_GRID_COLS}x{CARVE_GRID_ROWS} carve grid."
            )

        # Flip y-up (solver space) to the C grid's y-down rows.
        layout = {
            coord: (
                x_pos[coord] - min_x,
                height - (y_pos[coord] - min_y + sizes[coord][1]),
                sizes[coord][0],
                sizes[coord][1],
            )
            for coord in coords
        }
        _raise_on_overlap(layout)
        return layout, warnings

    def door_cells(
        self, coord: tuple[int, int]
    ) -> dict[str, tuple[str, int, int]]:
        """Fine edge cell of each door, as C ``hEdges``/``vEdges`` indices.

        Returns entries like ``("h", row, col)`` / ``("v", row, col)``; sides
        without a door are omitted. Two neighbours are physically connected
        only when their door cells are equal.
        """
        x, y, w, h = self.layout[coord]
        doors = self.rooms[coord].doors
        cells: dict[str, tuple[str, int, int]] = {}
        if doors[1] != -1:
            cells["top"] = ("h", y, x + doors[1])
        if doors[3] != -1:
            cells["bottom"] = ("h", y + h, x + w - 1 - doors[3])
        if doors[0] != -1:
            cells["left"] = ("v", y + h - 1 - doors[0], x)
        if doors[2] != -1:
            cells["right"] = ("v", y + doors[2], x + w)
        return cells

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
        """Coordinates reachable from (x, y) through an actual door.

        Coarse +y is up. A neighbour counts only when the two rooms' door cells
        on their shared edge are the *same* cell, so a mismatched pair (e.g.
        crew_bunks/radio_comms) stays an impassable wall exactly as rendered.
        """
        if (x, y) not in self.rooms:
            return []
        cells = self.door_cells((x, y))
        candidates = (
            ("right", (x + 1, y), "left"),
            ("left", (x - 1, y), "right"),
            ("top", (x, y + 1), "bottom"),
            ("bottom", (x, y - 1), "top"),
        )
        result: list[tuple[int, int]] = []
        for side, coord, other_side in candidates:
            if coord not in self.rooms or side not in cells:
                continue
            if self.door_cells(coord).get(other_side) == cells[side]:
                result.append(coord)
        return result
