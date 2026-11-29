"""Fine-grid helpers for movement, interaction and rendering.

Cells are room-local ``(x, y)`` offsets from the room's bottom-left corner:
``x`` grows to the right and ``y`` grows upward. The C renderer uses a y-down
absolute grid, so ``local_to_global`` performs the flip once when payloads are
written.
"""

from collections import deque
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from dm4llm.models.world import Item, Map, Room

DEFAULT_MAX_STEPS = 5

Node = tuple[tuple[int, int], tuple[int, int]]


def default_cell(room: "Room") -> tuple[int, int]:
    """Cell used for actors and items without an explicit position."""
    return (room.grid[0] // 2, room.grid[1] // 2)


def effective_item_cell(item: "Item", room: "Room") -> tuple[int, int]:
    """The item's bottom-left-relative cell, falling back to the room center."""
    return item.location if item.location is not None else default_cell(room)


def cells_within_reach(a: tuple[int, int], b: tuple[int, int]) -> bool:
    """Whether two cells are the same or immediately adjacent.

    This includes the eight surrounding cells (orthogonal and diagonal), i.e.
    Euclidean distance <= sqrt(2), and excludes anything two cells away.
    """
    return max(abs(a[0] - b[0]), abs(a[1] - b[1])) <= 1


def local_to_global(
    layout_entry: tuple[int, int, int, int], cell: tuple[int, int]
) -> tuple[int, int]:
    """Convert a bottom-left local cell to the C renderer's absolute grid."""
    x, y, _, height = layout_entry
    return (x + cell[0], y + height - 1 - cell[1])


def global_to_local(
    layout_entry: tuple[int, int, int, int], global_cell: tuple[int, int]
) -> tuple[int, int]:
    """Convert an absolute C-grid cell back to a bottom-left local cell."""
    x, y, _, height = layout_entry
    return (global_cell[0] - x, y + height - 1 - global_cell[1])


def _cell_in_room(room: "Room", cell: tuple[int, int]) -> bool:
    return 0 <= cell[0] < room.grid[0] and 0 <= cell[1] < room.grid[1]


def passage_cells(
    world: "Map", coord: tuple[int, int], neighbour: tuple[int, int]
) -> tuple[tuple[int, int], tuple[int, int]] | None:
    """Door-adjacent exit/entry cells between two vertically or horizontally
    adjacent rooms, or None when the rooms are not actual door neighbours.
    """
    if neighbour not in world.neighbors(*coord):
        return None

    here = world.rooms[coord]
    there = world.rooms[neighbour]
    width, height = here.grid[0], here.grid[1]
    other_width, other_height = there.grid[0], there.grid[1]
    doors, other_doors = here.doors, there.doors

    if neighbour == (coord[0] + 1, coord[1]):
        return (
            (width - 1, height - 1 - doors[2]),
            (0, other_doors[0]),
        )
    if neighbour == (coord[0] - 1, coord[1]):
        return (
            (0, doors[0]),
            (other_width - 1, other_height - 1 - other_doors[2]),
        )
    if neighbour == (coord[0], coord[1] + 1):
        return (
            (doors[1], height - 1),
            (other_width - 1 - other_doors[3], 0),
        )
    if neighbour == (coord[0], coord[1] - 1):
        return (
            (width - 1 - doors[3], 0),
            (other_doors[1], other_height - 1),
        )
    return None


def door_passages(world: "Map") -> dict[Node, list[Node]]:
    """Adjacency of door-adjacent cells across aligned doors."""
    passages: dict[Node, list[Node]] = {}
    for coord in world.rooms:
        for neighbour in world.neighbors(*coord):
            pair = passage_cells(world, coord, neighbour)
            if pair is None:
                continue
            exit_cell, entry_cell = pair
            here: Node = (coord, exit_cell)
            there: Node = (neighbour, entry_cell)
            passages.setdefault(here, []).append(there)
            passages.setdefault(there, []).append(here)
    return passages


def shortest_path(
    world: "Map",
    start: Node,
    goal: Node,
    allowed_rooms: set[tuple[int, int]] | None = None,
) -> list[Node] | None:
    """Shortest walkable path between two room cells.

    Movement is orthogonal only; crossing an aligned door is one extra step
    between the two door-adjacent cells. ``allowed_rooms`` restricts the search
    to the listed coarse rooms. Returns None when the goal is unreachable.
    """
    start_coord, start_cell = start
    goal_coord, goal_cell = goal
    if start_coord not in world.rooms or goal_coord not in world.rooms:
        return None
    if not _cell_in_room(world.rooms[start_coord], start_cell):
        return None
    if not _cell_in_room(world.rooms[goal_coord], goal_cell):
        return None
    if allowed_rooms is not None and (
        start_coord not in allowed_rooms or goal_coord not in allowed_rooms
    ):
        return None

    passages = door_passages(world)
    queue: deque[Node] = deque([start])
    parent: dict[Node, Node | None] = {start: None}

    while queue:
        node = queue.popleft()
        if node == goal:
            path: list[Node] = []
            current: Node | None = node
            while current is not None:
                path.append(current)
                current = parent[current]
            path.reverse()
            return path

        coord, cell = node
        room = world.rooms[coord]
        neighbours: list[Node] = []
        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            candidate = (cell[0] + dx, cell[1] + dy)
            if _cell_in_room(room, candidate):
                neighbours.append((coord, candidate))
        neighbours.extend(passages.get(node, ()))

        for neighbour in neighbours:
            if neighbour in parent:
                continue
            if allowed_rooms is not None and neighbour[0] not in allowed_rooms:
                continue
            parent[neighbour] = node
            queue.append(neighbour)

    return None
