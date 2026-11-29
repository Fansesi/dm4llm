"""Checks for room-relative item positions sent to the C renderer."""

from dm4llm.actor import Actor
from dm4llm.app.renderer_payload import (
    _ACTOR_STRUCT,
    _ROOM_STRUCT,
    MapState,
)
from dm4llm.bridge import _actor_payload
from dm4llm.dm import DungeonMaster
from dm4llm.models.world import Action, ActionInfo, Item, Map, Room
from dm4llm.tools import interact_with


def _world_with(items):
    room = Room(id="room_test", includes=items, grid=(4, 3))
    return Map(rooms={(0, 0): room})


def _room_items(payload):
    room = _ROOM_STRUCT.unpack_from(payload, 4)
    return [
        (room[11 + index * 3], room[12 + index * 3]) for index in range(room[9])
    ]


def test_explicit_and_clustered_item_positions():
    world = _world_with(
        [
            Item(id="item_positioned", desc="", weight=1, location=(1, 2)),
            Item(id="item_cluster_a", desc="", weight=1),
            Item(id="item_cluster_b", desc="", weight=1),
        ]
    )
    assert _room_items(MapState(world).as_shm_payload()) == [
        (1, 2),
        (2, 1),
        (2, 1),
    ]


def test_item_locations_must_fit_the_room():
    try:
        _world_with(
            [Item(id="item_outside", desc="", weight=1, location=(4, 0))]
        )
    except ValueError:
        pass
    else:
        raise AssertionError("out-of-room item location was accepted")


def test_dropped_items_land_on_the_actor_cell():
    item = Item(
        id="item_tool",
        desc="",
        weight=1,
        location=(2, 1),
        actions=[
            ActionInfo(action=Action.TAKE),
            ActionInfo(action=Action.DROP),
        ],
    )
    world = _world_with([item])
    dm = DungeonMaster(world)
    actor = Actor(client=None, name="Test")
    dm.register_actor(actor)

    interact_with(item.id, Action.TAKE, actor, dm)
    interact_with(item.id, Action.DROP, actor, dm)

    dropped = world.rooms[(0, 0)].includes[0]
    # The actor starts at the room-center cell, so the dropped item lands there.
    assert dropped.location == (2, 1)
    assert _room_items(MapState(world).as_shm_payload()) == [(2, 1)]


def test_shared_map_payload_matches_c_struct_size():
    assert _ROOM_STRUCT.size == 708
    assert 8 + 4 + _ROOM_STRUCT.size * 16 == 11340


def test_actor_payload_matches_c_struct_size():
    assert _ACTOR_STRUCT.size == 84
    assert 8 + _ACTOR_STRUCT.size == 92


def test_actor_payload_marks_active_turn():
    world = _world_with([])
    dm = DungeonMaster(world)
    actor = Actor(client=None, name="Test")
    dm.register_actor(actor)

    active = _actor_payload(dm, actor, is_active=True).as_shm_payload()
    inactive = _actor_payload(dm, actor).as_shm_payload()
    assert _ACTOR_STRUCT.unpack(active)[-1] == 1
    assert _ACTOR_STRUCT.unpack(inactive)[-1] == 0


def test_example_map_payload_packs_to_fixed_shared_memory_size():
    assert len(MapState(Map.load()).as_shm_payload()) == 11332


def main():
    tests = [
        test_explicit_and_clustered_item_positions,
        test_item_locations_must_fit_the_room,
        test_dropped_items_land_on_the_actor_cell,
        test_shared_map_payload_matches_c_struct_size,
        test_actor_payload_matches_c_struct_size,
        test_actor_payload_marks_active_turn,
        test_example_map_payload_packs_to_fixed_shared_memory_size,
    ]
    for test in tests:
        test()
        print(f"ok  {test.__name__}")
    print(f"{len(tests)} item-location tests passed")


if __name__ == "__main__":
    main()
