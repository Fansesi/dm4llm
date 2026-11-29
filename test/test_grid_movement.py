"""Standalone assertions for fine-grid movement, reach and step budgets.

Runs without any test framework or network access:

    uv run python test/test_grid_movement.py
"""

import os
import sys

sys.path.insert(
    0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src")
)

from dm4llm.actor import Actor
from dm4llm.app.renderer_payload import _ACTOR_STRUCT
from dm4llm.bridge import _actor_payload
from dm4llm.dm import DungeonMaster
from dm4llm.models.grid import (
    cells_within_reach,
    default_cell,
    effective_item_cell,
    global_to_local,
    local_to_global,
    passage_cells,
    shortest_path,
)
from dm4llm.models.world import Action, ActionInfo, Item, Map, Room
from dm4llm.tools import (
    TM,
    configure_movement_tools,
    examine_surroundings,
    give_item,
    interact_with,
    move_to,
)


def make_room(items=(), grid=(5, 5), room_id="room_test"):
    return Map(rooms={(0, 0): Room(id=room_id, includes=list(items), grid=grid)})


def make_actor(name="Maya", cell=None, max_steps=3):
    return Actor(client=None, name=name, cell=cell, max_steps=max_steps)


def test_default_and_effective_cells():
    room = Room(id="room_test", includes=[], grid=(4, 3))
    positioned = Item(id="item_a", desc="", weight=1, location=(1, 2))
    unpositioned = Item(id="item_b", desc="", weight=1)

    assert default_cell(room) == (2, 1)
    assert effective_item_cell(positioned, room) == (1, 2)
    assert effective_item_cell(unpositioned, room) == (2, 1)


def test_local_global_conversion_round_trips():
    # data/map.json: airlock_staging has C-grid layout (0, 13, 4, 3).
    layout = (0, 13, 4, 3)
    assert local_to_global(layout, (0, 0)) == (0, 15)
    assert local_to_global(layout, (2, 2)) == (2, 13)
    for cell in ((0, 0), (1, 2), (3, 1)):
        assert global_to_local(layout, local_to_global(layout, cell)) == cell


def test_intra_room_path_and_step_count():
    world = Map.load()
    path = shortest_path(world, ((0, 0), (2, 1)), ((0, 0), (0, 2)))

    assert path is not None
    assert path[0] == ((0, 0), (2, 1))
    assert path[-1] == ((0, 0), (0, 2))
    assert len(path) - 1 == 3


def test_cross_room_path_uses_the_aligned_door():
    world = Map.load()
    exit_cell, entry_cell = passage_cells(world, (0, 0), (0, 1))
    assert (exit_cell, entry_cell) == ((2, 2), (1, 0))

    path = shortest_path(world, ((0, 0), (2, 2)), ((0, 1), (1, 3)))

    assert path is not None
    assert ((0, 0), exit_cell) in path
    assert ((0, 1), entry_cell) in path
    assert path.index(((0, 1), entry_cell)) == (path.index(((0, 0), exit_cell)) + 1)
    assert len(path) - 1 == 4


def test_walls_without_a_door_block_the_path():
    world = Map(
        rooms={
            (0, 0): Room(id="room_a", includes=[], grid=(3, 3)),
            (1, 0): Room(id="room_b", includes=[], grid=(3, 3)),
        }
    )
    assert world.neighbors(0, 0) == []
    assert (
        shortest_path(
            world,
            ((0, 0), (2, 1)),
            ((1, 0), (0, 1)),
            allowed_rooms={(0, 0), (1, 0)},
        )
        is None
    )


def test_partial_move_consumes_budget_and_reports_remainder():
    world = Map.load()
    dm = DungeonMaster(world)
    actor = make_actor(cell=(2, 1), max_steps=2)
    dm.register_actor(actor)

    out = move_to(x=0, y=2, actor=actor, dm=dm)

    assert "2 steps" in out
    assert "1 step still to go" in out
    assert actor.location == (0, 0)
    assert actor.cell == (0, 1)
    assert actor.steps_left == 0

    # A second call cannot move until the next turn refills the budget.
    blocked = move_to(x=0, y=2, actor=actor, dm=dm)
    assert "no movement steps left" in blocked

    actor.begin_turn()
    out = move_to(x=0, y=2, actor=actor, dm=dm)
    assert "1 step" in out
    assert actor.cell == (0, 2)
    assert actor.steps_left == 1


def test_cross_room_move_goes_through_the_door():
    world = Map.load()
    dm = DungeonMaster(world)
    actor = make_actor(cell=(2, 2), max_steps=4)
    dm.register_actor(actor)

    out = move_to(x=1, y=0, room_id="room_recreation_lounge", actor=actor, dm=dm)

    assert "Recreation Lounge" in out
    assert actor.location == (0, 1)
    assert actor.cell == (1, 0)


def test_move_to_rejects_non_neighbour_and_out_of_bounds():
    world = Map.load()
    dm = DungeonMaster(world)
    actor = make_actor(cell=(2, 1), max_steps=3)
    dm.register_actor(actor)

    not_neighbour = move_to(x=0, y=0, room_id="room_central_hub", actor=actor, dm=dm)
    assert "not a directly connected" in not_neighbour
    assert actor.location == (0, 0)

    outside = move_to(x=9, y=9, actor=actor, dm=dm)
    assert "outside" in outside
    assert actor.cell == (2, 1)


def test_leave_room_without_cell_uses_door_entry():
    world = Map.load()
    dm = DungeonMaster(world)
    actor = make_actor(cell=(2, 1), max_steps=3)
    dm.register_actor(actor)

    out = move_to(room_id="room_meteorology_lab", actor=actor, dm=dm)

    assert "Meteorology Lab" in out
    assert actor.location == (1, 0)
    assert actor.cell == (0, 1)  # the door entry cell of the neighbour
    assert actor.steps_left == 1


def test_leave_room_stops_at_the_door_when_budget_runs_out():
    world = Map.load()
    dm = DungeonMaster(world)
    actor = make_actor(cell=(2, 1), max_steps=1)
    dm.register_actor(actor)

    out = move_to(room_id="room_meteorology_lab", actor=actor, dm=dm)

    assert "1 step still to go" in out
    assert actor.location == (0, 0)  # still on this side of the door
    assert actor.cell == (3, 1)  # standing on the door cell
    assert actor.steps_left == 0

    actor.begin_turn()
    out = move_to(room_id="room_meteorology_lab", actor=actor, dm=dm)
    assert actor.location == (1, 0)
    assert actor.cell == (0, 1)


def test_leave_without_cell_requires_a_neighbour():
    world = Map.load()
    dm = DungeonMaster(world)
    actor = make_actor(cell=(2, 1))
    dm.register_actor(actor)

    not_neighbour = move_to(room_id="room_central_hub", actor=actor, dm=dm)
    assert "not a directly connected" in not_neighbour

    same_room = move_to(room_id="room_airlock_staging", actor=actor, dm=dm)
    assert "Give the destination cell as x and y" in same_room

    unknown = move_to(room_id="room_bogus", actor=actor, dm=dm)
    assert "no room" in unknown

    assert actor.location == (0, 0)
    assert actor.cell == (2, 1)


def test_move_to_needs_a_cell_or_a_neighbour():
    world = Map.load()
    dm = DungeonMaster(world)
    actor = make_actor(cell=(2, 1))
    dm.register_actor(actor)

    neither = move_to(actor=actor, dm=dm)
    assert "Give the destination cell as x and y" in neither

    half = move_to(x=1, actor=actor, dm=dm)
    assert "Give both x and y" in half

    assert actor.cell == (2, 1)


def test_move_schema_makes_coordinates_optional():
    schema = TM.get_tool("move_to").parameters_schema
    properties = schema["properties"]

    assert "x" not in schema.get("required", [])
    assert "y" not in schema.get("required", [])
    # Optional parameters must keep their real type, not fall back to string.
    assert properties["x"]["type"] == "integer"
    assert properties["y"]["type"] == "integer"
    assert properties["room_id"]["type"] == "string"


def test_surroundings_report_actor_and_item_cells():
    item = Item(
        id="item_widget",
        desc="A small widget.",
        weight=1,
        location=(1, 3),
    )
    world = make_room([item])
    dm = DungeonMaster(world)
    actor = make_actor(cell=(2, 2))
    dm.register_actor(actor)

    out = examine_surroundings(actor, dm)

    assert "cell (2, 2)" in out
    assert "item_widget at cell (1, 3)" in out
    assert "interact with an item" in out


def test_interaction_reach_is_same_or_adjacent_cell():
    item = Item(
        id="item_widget",
        desc="A small widget.",
        weight=1,
        location=(2, 2),
        actions=[ActionInfo(action=Action.INSPECT)],
    )
    world = make_room([item])
    dm = DungeonMaster(world)
    actor = make_actor(cell=(3, 2))
    dm.register_actor(actor)

    assert cells_within_reach((2, 2), (3, 2))
    assert cells_within_reach((2, 2), (3, 3))
    assert not cells_within_reach((2, 2), (4, 2))

    assert "A small widget" in interact_with("item_widget", Action.INSPECT, actor, dm)

    actor.cell = (3, 3)  # diagonal neighbour
    assert "A small widget" in interact_with("item_widget", Action.INSPECT, actor, dm)

    actor.cell = (4, 2)  # two cells away
    refused = interact_with("item_widget", Action.INSPECT, actor, dm)
    assert "too far" in refused or "Move to its cell" in refused
    assert "(4, 2)" in refused and "(2, 2)" in refused


def test_drop_places_item_on_the_actor_cell():
    item = Item(
        id="item_widget",
        desc="A small widget.",
        weight=1,
        location=(2, 2),
        actions=[ActionInfo(action=Action.TAKE), ActionInfo(action=Action.DROP)],
    )
    world = make_room([item])
    dm = DungeonMaster(world)
    actor = make_actor(cell=(1, 1))
    dm.register_actor(actor)

    interact_with("item_widget", Action.TAKE, actor, dm)
    interact_with("item_widget", Action.DROP, actor, dm)

    dropped = world.rooms[(0, 0)].includes[0]
    assert dropped.location == (1, 1)


def test_actor_handover_requires_adjacent_cells():
    world = make_room()
    dm = DungeonMaster(world)
    maya = make_actor(name="Maya", cell=(0, 0))
    elias = make_actor(name="Elias", cell=(1, 1))
    dm.register_actor(maya)
    dm.register_actor(elias)

    first = Item(id="item_first", desc="", weight=1)
    second = Item(id="item_second", desc="", weight=1)
    maya.inventory.add(first)
    maya.inventory.add(second)

    assert "hand" in give_item("item_first", "Elias", maya, dm)
    assert elias.inventory.get("item_first") is not None

    elias.cell = (3, 3)  # too far away
    refused = give_item("item_second", "Elias", maya, dm)
    assert "too far" in refused
    assert maya.inventory.get("item_second") is not None


def test_actor_payload_uses_the_real_cell():
    world = make_room(grid=(5, 5))
    dm = DungeonMaster(world)
    actor = make_actor(cell=(3, 1))
    dm.register_actor(actor)

    payload = _actor_payload(dm, actor).as_shm_payload()
    unpacked = _ACTOR_STRUCT.unpack(payload)
    assert unpacked[1:3] == (0, 0)  # room origin
    assert unpacked[3:5] == (3, 3)  # local (3, 1) in a 5-high room


def test_no_grid_movement_restores_room_only_tool():
    item = Item(
        id="item_widget",
        desc="A small widget.",
        weight=1,
        location=(0, 0),
        actions=[ActionInfo(action=Action.INSPECT)],
    )
    world = make_room([item])
    dm = DungeonMaster(world, grid_movement=False)
    actor = make_actor(cell=(1, 1))
    dm.register_actor(actor)

    assert actor.cell is None
    # Without grids, room membership alone is enough to interact.
    assert "A small widget" in interact_with("item_widget", Action.INSPECT, actor, dm)

    configure_movement_tools(False)
    schema = TM.get_tool("move_to").parameters_schema
    assert schema["required"] == ["room_id"]
    assert "x" not in schema["properties"]

    configure_movement_tools(True)
    schema = TM.get_tool("move_to").parameters_schema
    # Grid movement takes an optional cell plus an optional neighbour room_id.
    assert "required" not in schema
    assert set(schema["properties"]) == {"x", "y", "room_id"}


def main():
    tests = [
        test_default_and_effective_cells,
        test_local_global_conversion_round_trips,
        test_intra_room_path_and_step_count,
        test_cross_room_path_uses_the_aligned_door,
        test_walls_without_a_door_block_the_path,
        test_partial_move_consumes_budget_and_reports_remainder,
        test_cross_room_move_goes_through_the_door,
        test_move_to_rejects_non_neighbour_and_out_of_bounds,
        test_leave_room_without_cell_uses_door_entry,
        test_leave_room_stops_at_the_door_when_budget_runs_out,
        test_leave_without_cell_requires_a_neighbour,
        test_move_to_needs_a_cell_or_a_neighbour,
        test_move_schema_makes_coordinates_optional,
        test_surroundings_report_actor_and_item_cells,
        test_interaction_reach_is_same_or_adjacent_cell,
        test_drop_places_item_on_the_actor_cell,
        test_actor_handover_requires_adjacent_cells,
        test_actor_payload_uses_the_real_cell,
        test_no_grid_movement_restores_room_only_tool,
    ]
    for test in tests:
        test()
        print(f"ok  {test.__name__}")
    print(f"{len(tests)} grid-movement tests passed")


if __name__ == "__main__":
    main()
