"""Checks that renderer updates avoid unchanged actor and map payloads."""

from types import SimpleNamespace
from unittest.mock import call, patch

from dm4llm.__main__ import switch_active_actor
from dm4llm.app.renderer_payload import MapState
from dm4llm.bridge import RendererSession
from dm4llm.models.world import Item, Map, Room


class _Process:
    def poll(self):
        return None


class _MapSharedMemory:
    def __init__(self):
        self.writes = []

    def write(self, payload):
        self.writes.append(payload)

    def is_read(self):
        return True


def test_actor_switch_only_writes_previous_and_current_actor():
    actor_state_shms = {
        name: object() for name in ("previous", "current", "unchanged")
    }

    dm = SimpleNamespace(actors={name: object() for name in actor_state_shms})

    with patch("dm4llm.__main__.update_app") as update:
        switch_active_actor(actor_state_shms, dm, "previous", "current")

    assert update.call_args_list == [
        call(
            shm=actor_state_shms["previous"],
            dm=dm,
            actor=dm.actors["previous"],
            is_active=False,
        ),
        call(
            shm=actor_state_shms["current"],
            dm=dm,
            actor=dm.actors["current"],
            is_active=True,
        ),
    ]


def test_unchanged_map_does_not_send_a_payload():
    world = Map(
        rooms={
            (0, 0): Room(
                id="room_test",
                includes=[Item(id="item_tool", desc="", weight=1)],
                grid=(4, 3),
            )
        }
    )
    shm = _MapSharedMemory()
    session = RendererSession(_Process(), shm, MapState(world).item_signature())

    session.update_map(world)
    assert shm.writes == []

    world.rooms[(0, 0)].includes.clear()
    session.update_map(world)
    assert len(shm.writes) == 1
    assert isinstance(shm.writes[0], MapState)


def main():
    tests = [
        test_actor_switch_only_writes_previous_and_current_actor,
        test_unchanged_map_does_not_send_a_payload,
    ]
    for test in tests:
        test()
        print(f"ok  {test.__name__}")
    print(f"{len(tests)} renderer sync tests passed")


if __name__ == "__main__":
    main()
