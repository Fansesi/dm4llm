import subprocess

from loguru import logger
from pydantic import BaseModel

from llmconverser.app.shm import SHMWrapper
from llmconverser.models.world import Map


class SHMActorPayload(BaseModel):
    """Twin of C struct `ActorData` (field order must match)."""

    name: str
    room_loc: tuple[int, int]
    grid_loc: tuple[int, int]
    animation_id: str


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


class SHMMapPayload(BaseModel):
    """Twin of C struct `Map`, minus the sequence/shutdown header."""

    room_count: int
    rooms: list[SHMRoomPayload]


def actor_shm_name(actor) -> str:
    """Shared-memory block name for an actor's state (also passed to bin/app)."""
    return f"{actor.name.lower()}_state"


def _actor_payload(dm, actor) -> SHMActorPayload:
    """Fine-grid state for `actor`: its room origin and the cell it stands on."""
    x, y, w, h = dm.map.layout[actor.location]
    return SHMActorPayload(
        name=actor.name,
        room_loc=(x, y),
        grid_loc=(x + w // 2, y + h // 2),
        animation_id="idle",
    )


def create_actor_state_shm(actor, dm):
    payload = _actor_payload(dm, actor)
    actor_state = SHMWrapper(name=actor_shm_name(actor), model=payload)
    actor_state.write(payload)  # show the actor before the first round ends
    return actor_state


def initialize_app(map: Map, actors=()) -> subprocess.Popen:
    proc = subprocess.Popen(
        ["./bin/app", *[actor_shm_name(actor) for actor in actors]],
        stdin=subprocess.PIPE,
        text=True,
        bufsize=1,
    )

    # Populate SHMMapPayload with room data
    layout = map.layout
    for warning in map.layout_warnings:
        logger.warning(f"Map layout: {warning}")

    payload = SHMMapPayload(
        room_count=len(map.rooms),
        rooms=[
            SHMRoomPayload(id=room.id, x=x, y=y, w=w, h=h, doors=room.doors)
            for (cx, cy), room in map.rooms.items()
            for (x, y, w, h) in [layout[(cx, cy)]]
        ],
    )
    # static=True sizes the buffer from the schema (max_elements/default_str_bytes),
    # which is exactly what SHMWrapper.write packs; actual-size sizing is too small.
    map_shm = SHMWrapper(name="map_shm", model=payload)
    map_shm.write(payload)
    map_shm.wait_till_read()
    map_shm.cleanup()

    return proc


def update_app(shm, dm, actor):
    # Send fine-grid coordinates: the C side renders cells, not coarse rooms.
    shm.write(_actor_payload(dm, actor))
