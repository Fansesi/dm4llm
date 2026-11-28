import subprocess
import time

from loguru import logger
from pydantic import BaseModel

from dm4llm.app.shm import SHMWrapper
from dm4llm.models.world import Map


class SHMActorPayload(BaseModel):
    """Twin of C struct `ActorData` (field order must match)."""

    name: str
    room_loc: tuple[int, int]
    grid_loc: tuple[int, int]
    animation_id: str
    is_active: int


class SHMItemPayload(BaseModel):
    """Twin of C struct `RoomItem`; positions are room-relative cell offsets."""

    id: str
    x: int
    y: int


class SHMRoomPayload(BaseModel):
    """Twin of C struct `Room`."""

    # room name to print
    id: str
    # layout
    x: int
    y: int
    w: int
    h: int
    # (left, top, right, bottom) distances; -1 = no door
    doors: tuple[int, int, int, int]
    item_count: int
    items: list[SHMItemPayload]


class SHMMapPayload(BaseModel):
    """Twin of C struct `Map`, minus the sequence/shutdown header."""

    room_count: int
    rooms: list[SHMRoomPayload]


MAX_ROOMS = 16
MAX_ITEMS_PER_ROOM = 16


def _map_payload(map: Map) -> SHMMapPayload:
    """Build the fixed-capacity C payload, placing unspecified items together."""
    if len(map.rooms) > MAX_ROOMS:
        raise ValueError(
            f"Renderer supports at most {MAX_ROOMS} rooms; "
            f"map has {len(map.rooms)}."
        )

    rooms = []
    for (cx, cy), room in map.rooms.items():
        if len(room.includes) > MAX_ITEMS_PER_ROOM:
            raise ValueError(
                f"Renderer supports at most {MAX_ITEMS_PER_ROOM} items in "
                f"{room.id}; room has {len(room.includes)}."
            )
        x, y, w, h = map.layout[(cx, cy)]
        items = [
            SHMItemPayload(
                id=item.id,
                x=item.location[0] if item.location is not None else w // 2,
                y=item.location[1] if item.location is not None else h // 2,
            )
            for item in room.includes
        ]
        rooms.append(
            SHMRoomPayload(
                id=room.id,
                x=x,
                y=y,
                w=w,
                h=h,
                doors=room.doors,
                item_count=len(items),
                items=items,
            )
        )
    return SHMMapPayload(room_count=len(rooms), rooms=rooms)


def actor_shm_name(actor) -> str:
    """Shared-memory block name for an actor's state (also passed to bin/app)."""
    return f"{actor.name.lower()}_state"


def _actor_payload(dm, actor, is_active: bool = False) -> SHMActorPayload:
    """Fine-grid state for `actor`: its room origin and the cell it stands on."""
    x, y, w, h = dm.map.layout[actor.location]
    return SHMActorPayload(
        name=actor.name,
        room_loc=(x, y),
        grid_loc=(x + w // 2, y + h // 2),
        animation_id="idle",
        is_active=int(is_active),
    )


def create_actor_state_shm(actor, dm, is_active: bool = False):
    payload = _actor_payload(dm, actor, is_active)
    actor_state = SHMWrapper(name=actor_shm_name(actor), model=payload)
    actor_state.write(payload)  # show the actor before the first round ends
    return actor_state


class RendererSession:
    """Owns the renderer process and the map shared-memory lifecycle."""

    def __init__(self, process: subprocess.Popen, map_shm: SHMWrapper):
        self.process = process
        self._map_shm = map_shm
        self._closed = False

    def update_map(self, map: Map):
        """Publish room-item changes and wait until the renderer has copied them."""
        if self._closed:
            raise RuntimeError("Renderer session is closed.")

        self._map_shm.write(_map_payload(map))
        while not self._map_shm.is_read():
            if self.process.poll() is not None:
                return
            time.sleep(0.01)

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

    payload = _map_payload(map)
    # The static schema capacity must match the C struct, not just current list lengths.
    map_shm = SHMWrapper(name="map_shm", model=payload)
    map_shm.write(payload)
    map_shm.wait_till_read()

    return RendererSession(proc, map_shm)


def update_app(shm, dm, actor, is_active: bool = False):
    # Send fine-grid coordinates: the C side renders cells, not coarse rooms.
    shm.write(_actor_payload(dm, actor, is_active))
