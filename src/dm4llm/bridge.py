import subprocess
import time

from loguru import logger

from dm4llm.app.renderer_payload import ActorState, MapItemSignature, MapState
from dm4llm.app.shm import SHMWrapper
from dm4llm.models.grid import default_cell, local_to_global
from dm4llm.models.world import Map


def actor_shm_name(actor) -> str:
    """Shared-memory block name for an actor's state (also passed to bin/app)."""
    return f"{actor.name.lower()}_state"


def _actor_payload(dm, actor, is_active: bool = False) -> ActorState:
    """Fine-grid state for `actor`: its room origin and the cell it stands on."""
    layout = dm.map.layout[actor.location]
    x, y, _, _ = layout
    room = dm.map.get_room(*actor.location)
    cell = actor.cell
    if cell is None and room is not None:
        cell = default_cell(room)
    if cell is None:
        cell = (layout[2] // 2, layout[3] // 2)
    return ActorState(
        name=actor.name,
        room_loc=(x, y),
        grid_loc=local_to_global(layout, cell),
        is_active=is_active,
    )


def create_actor_state_shm(actor, dm, is_active: bool = False):
    payload = _actor_payload(dm, actor, is_active)
    actor_state = SHMWrapper(name=actor_shm_name(actor), payload=payload)
    actor_state.write(payload)  # show the actor before the first round ends
    return actor_state


class RendererSession:
    """Owns the renderer process and the map shared-memory lifecycle."""

    def __init__(
        self,
        process: subprocess.Popen,
        map_shm: SHMWrapper,
        item_signature: MapItemSignature,
    ):
        self.process = process
        self._map_shm = map_shm
        self._item_signature = item_signature
        self._closed = False

    def update_map(self, map: Map):
        """Publish room-item changes and wait until the renderer has copied them."""
        if self._closed:
            raise RuntimeError("Renderer session is closed.")

        payload = MapState(map)
        item_signature = payload.item_signature()
        if item_signature == self._item_signature:
            return

        self._map_shm.write(payload)
        while not self._map_shm.is_read():
            if self.process.poll() is not None:
                return
            time.sleep(0.01)
        self._item_signature = item_signature

    def close(self):
        """Release shared memory while leaving the final renderer frame visible."""
        if not self._closed:
            self._map_shm.cleanup()
            self._closed = True


def initialize_app(map: Map, actors=()) -> RendererSession:
    proc = subprocess.Popen(
        ["./bin/app", *[actor_shm_name(actor) for actor in actors]],
        stdin=subprocess.PIPE,
        text=True,
        bufsize=1,
    )

    for warning in map.layout_warnings:
        logger.warning(f"Map layout: {warning}")

    payload = MapState(map)
    map_shm = SHMWrapper(name="map_shm", payload=payload)
    map_shm.write(payload)
    map_shm.wait_till_read()

    return RendererSession(proc, map_shm, payload.item_signature())


def update_app(shm, dm, actor, is_active: bool = False):
    # Send fine-grid coordinates: the C side renders cells, not coarse rooms.
    shm.write(_actor_payload(dm, actor, is_active))
