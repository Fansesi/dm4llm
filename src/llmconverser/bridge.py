import subprocess

from pydantic import BaseModel

from llmconverser.app.shm import SHMWrapper
from llmconverser.models.world import Map


class SHMPayload(BaseModel):
    room_loc: tuple[int, int]
    grid_loc: tuple[int, int]
    animation_id: str


def create_actor_state_shm(actor):
    dummy_payload = SHMPayload(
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

    map_shm = SHMWrapper(name="map_shm", model=Map, max_elements=len(map.rooms))
    map_shm.write(map)
    map_shm.wait_till_read()
    map_shm.cleanup()

    return proc


def update_app(shm, dm, actor):
    payload = SHMPayload(
        room_loc=actor.location, grid_loc=(0, 0), animation_id="no_animation"
    )
    shm.write(payload)
