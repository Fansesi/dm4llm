import subprocess

from pydantic import BaseModel

from llmconverser.app.shm import SHMWrapper
from llmconverser.models.world import Map, Room


class SHMActorPayload(BaseModel):
    room_loc: tuple[int, int]
    grid_loc: tuple[int, int]
    animation_id: str


class SHMRoomPayload(BaseModel):
    """Twin of C struct `Room`"""

    id: str
    x: int
    y: int
    w: int
    h: int


class SHMMapPayload(BaseModel):
    rooms: list[SHMRoomPayload]


def layout_rooms(rooms: dict[tuple[int, int], Room], min_size: int = 1):
    """Coarse (cx,cy) -> fine (x, y, w, h).

    Rooms sharing a coarse column share a width, rooms sharing a coarse row
    share a height. Every 4-adjacent coarse pair therefore becomes one exact
    shared edge, so CarveRoom + GenerateEdgesAndDoors yield a door for each.
    """
    cols = sorted({cx for cx, _ in rooms})
    rows = sorted({cy for _, cy in rooms})

    col_w = {c: min_size for c in cols}
    row_h = {r: min_size for r in rows}
    for (cx, cy), room in rooms.items():
        w, h = room.grid  # e.g. (3, 2)
        col_w[cx] = max(col_w[cx], w)
        row_h[cy] = max(row_h[cy], h)

    x_of, acc = {}, 0
    for c in cols:
        x_of[c] = acc
        acc += col_w[c]
    total_w = acc

    y_of, acc = {}, 0
    for r in rows:
        y_of[r] = acc
        acc += row_h[r]
    total_h = acc

    layout = {
        (cx, cy): (x_of[cx], y_of[cy], col_w[cx], row_h[cy])
        for (cx, cy) in rooms
    }
    return layout, (total_w, total_h)


def create_actor_state_shm(actor):
    dummy_payload = SHMActorPayload(
        room_loc=(0, 0), grid_loc=(0, 0), animation_id="dummy_animation"
    )
    actor_state = SHMWrapper(
        name=f"{actor.name.lower()}_state", model=dummy_payload, static=False
    )
    return actor_state


def initialize_app(map: Map) -> subprocess.Popen:
    proc = subprocess.Popen(
        ["./bin/app"], stdin=subprocess.PIPE, text=True, bufsize=1
    )

    # Populate SHMMapPayload with room data
    layout, (total_w, total_h) = layout_rooms(map.rooms)
    if total_w > 20 or total_h > 20:  # GRID_COLS / GRID_ROWS
        raise ValueError(
            f"layout {total_w}x{total_h} exceeds the 20x20 carve grid"
        )

    payload = SHMMapPayload(
        rooms=[
            SHMRoomPayload(id=room.id, x=x, y=y, w=w, h=h)
            for (cx, cy), room in map.rooms.items()
            for (x, y, w, h) in [layout[(cx, cy)]]
        ]
    )
    map_shm = SHMWrapper(name="map_shm", model=payload, static=False)
    map_shm.write(payload)
    map_shm.wait_till_read()
    map_shm.cleanup()

    return proc


def update_app(shm, dm, actor):
    payload = SHMActorPayload(
        room_loc=actor.location, grid_loc=(0, 0), animation_id="no_animation"
    )
    shm.write(payload)
