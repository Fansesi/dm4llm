import subprocess
import time

from llmconverser.app.shm import SHMWrapper
from llmconverser.models.world import Map


def create_game_state_shm():
    pass


def initialize_app(map: Map) -> subprocess.Popen:
    proc = subprocess.Popen(
        ["./bin/app"], stdin=subprocess.PIPE, text=True, bufsize=1
    )

    map_shm = SHMWrapper(name="map_shm", model=Map, max_elements=len(map.rooms))
    map_shm.write(map)
    time.sleep(0.5)

    return proc


def update_app():
    # TODO(burak): what exactly do we send it?
    pass
