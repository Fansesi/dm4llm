"""Render data/map.json with the C app, without the LLM loop.

Run with: uv run python test/render_map.py

Writes the computed layout to `map_shm`, launches ./bin/app, waits for it to
read the map, then holds the window open until you close it.
"""

import time
from loguru import logger
from llmconverser.bridge import initialize_app
from llmconverser.models.world import initialize_map


def main():
    world = initialize_map()
    proc = initialize_app(world)
    logger.debug("bin/app is rendering the map; close its window to exit.")
    try:
        while proc.poll() is None:
            time.sleep(0.2)
    except KeyboardInterrupt:
        proc.terminate()


if __name__ == "__main__":
    main()
