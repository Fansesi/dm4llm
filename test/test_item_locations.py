"""Checks for room-relative item positions sent to the C renderer."""

import struct

from dm4llm.actor import Actor
from dm4llm.app.utils import _extract_fmt_and_values, calculate_model_bytes
from dm4llm.bridge import (
    SHMActorPayload,
    SHMMapPayload,
    _actor_payload,
    _map_payload,
)
from dm4llm.dm import DungeonMaster
from dm4llm.models.world import Action, ActionInfo, Item, Map, Room
from dm4llm.tools import interact_with


def _world_with(items):
    room = Room(id="room_test", includes=items, grid=(4, 3))
    return Map(rooms={(0, 0): room})


def test_explicit_and_clustered_item_positions():
    world = _world_with(
        [
            Item(id="item_positioned", desc="", weight=1, location=(1, 2)),
            Item(id="item_cluster_a", desc="", weight=1),
            Item(id="item_cluster_b", desc="", weight=1),
        ]
    )
    payload = _map_payload(world)
    room = payload.rooms[0]

    assert room.item_count == 3
    assert [(item.x, item.y) for item in room.items] == [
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


def test_dropped_items_return_to_the_room_cluster():
    item = Item(
        id="item_tool",
        desc="",
        weight=1,
        location=(0, 0),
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
    assert dropped.location is None
    position = _map_payload(world).rooms[0].items[0]
    assert (position.x, position.y) == (2, 1)


def test_shared_map_payload_matches_c_struct_size():
    assert 8 + calculate_model_bytes(SHMMapPayload) == 11340


def test_actor_payload_matches_c_struct_size():
    assert 8 + calculate_model_bytes(SHMActorPayload) == 92


def test_actor_payload_marks_active_turn():
    world = _world_with([])
    dm = DungeonMaster(world)
    actor = Actor(client=None, name="Test")
    dm.register_actor(actor)

    assert _actor_payload(dm, actor, is_active=True).is_active == 1
    assert _actor_payload(dm, actor).is_active == 0


def test_example_map_payload_packs_to_fixed_shared_memory_size():
    payload = _map_payload(Map.load())
    fmt, values = _extract_fmt_and_values(
        payload, SHMMapPayload, max_elements=16, default_str_bytes=32
    )
    packed = struct.pack(f"={fmt}", *values)
    assert len(packed) == 11332


def main():
    tests = [
        test_explicit_and_clustered_item_positions,
        test_item_locations_must_fit_the_room,
        test_dropped_items_return_to_the_room_cluster,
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
