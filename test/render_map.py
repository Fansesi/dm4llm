"""Render data/map.json with the C app, without the LLM loop.

Run with: uv run python test/render_map.py

Writes the computed layout to `map_shm`, launches ./bin/app, waits for it to
read the map, then holds the window open until you close it.
"""

import argparse
import time

from loguru import logger

from dm4llm.bridge import initialize_app
from dm4llm.models.world import Map


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "-m",
        "--map",
        required=False,
        default="data/map.json",
        help="Map path to load.",
    )
    args = parser.parse_args()

    world = Map.load(args.map)
    renderer = initialize_app(world)
    logger.debug("bin/app is rendering the map; close its window to exit.")
    try:
        while renderer.process.poll() is None:
            time.sleep(0.2)
    except KeyboardInterrupt:
        renderer.process.terminate()
    finally:
        renderer.close()


if __name__ == "__main__":
    main()
