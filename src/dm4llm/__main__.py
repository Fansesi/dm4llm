import argparse
from pathlib import Path

from loguru import logger

from dm4llm.actor import LLMClient
from dm4llm.bridge import (
    create_actor_state_shm,
    initialize_app,
    update_app,
)
from dm4llm.dm import DungeonMaster
from dm4llm.models.scenario import Scenario
from dm4llm.tools import TM


def parse_args():
    parser = argparse.ArgumentParser(
        description="Run a dm4llm scenario against the local llama.cpp server."
    )
    parser.add_argument(
        "-s",
        "--scenario",
        required=True,
        type=Path,
        help="Scenario file to load a scenario.",
    )
    parser.add_argument(
        "--disable-renderer",
        action="store_true",
        help="Whether to disable C renderer.",
    )
    args = parser.parse_args()

    if not args.scenario.is_file():
        parser.error(f"scenario file not found: {args.scenario}")

    return args


def setup_logging(enable_file_logging: bool = True):
    import sys

    # Define the custom level (severity > 50 ensures highest priority)
    logger.level("GAME", no=60, color="<bold><magenta>")

    # Add dynamic method logger.game(...) to the logger instance
    logger.__class__.game = lambda self, message, *args, **kwargs: self.opt(
        depth=1
    ).log("GAME", message, *args, **kwargs)

    logger.remove()

    # stderr output
    format_ = "<green>{time:DD/MM|HH:mm:ss}</green>|<level>{level: <7}</level>|<cyan>{file}:{function}:{line}</cyan>| <level>{message}</level>"
    logger.add(sys.stderr, format=format_)

    # file output
    if enable_file_logging:
        filename = "logs/dm4llm_{time}.log"
        logger.add(filename, format=format_)

    logger.debug("Logger setup completed...")


def setup_world(scenario: Scenario) -> DungeonMaster:
    """Turn persisted scenario state into live runtime state.

    The map and the LLM client are runtime dependencies, not scenario data: the
    map is read from the scenario's ``map_path`` and the client is built here
    (once, shared by every actor) instead of being read from the file.
    """
    if not scenario.actors:
        raise SystemExit("Scenario defines no actors.")

    dm = DungeonMaster(scenario.load_map())
    client = LLMClient(TM)

    for state in scenario.actors:
        dm.register_actor(state.to_actor(client))

    for todo in scenario.todos:
        try:
            dm.assign_todo(todo)
        except ValueError as exc:
            # e.g. assigned to an actor the scenario does not define
            raise SystemExit(f"Invalid scenario: {exc}") from exc

    logger.debug(
        f"World ready: actors={dm.actor_names()}, todos={list(dm.todos)}."
    )
    return dm


def play_turn(dm, actor):
    dm_answer = dm.compose_for_tool_call(actor)
    logger.game(dm_answer)

    actor_tools_answer = actor.answer_tool(dm_answer, dm)
    logger.debug(actor_tools_answer)
    for tr in actor_tools_answer:
        logger.game(tr.get("response"))

    return (dm_answer, actor_tools_answer)


def main():
    setup_logging()
    args = parse_args()

    # Initialization of the scenario and world
    scenario = Scenario.load(args.scenario)
    dm = setup_world(scenario)
    actors = list(dm.actors.values())

    # Renderer initialization: one state block per registered actor.
    actor_state_shms = {}
    if not args.disable_renderer:
        initialize_app(dm.map, actors)
        actor_state_shms = {
            name: create_actor_state_shm(actor, dm)
            for name, actor in dm.actors.items()
        }

    # Main gameplay loop
    while True:
        try:
            logger.game(f"################ ROUND {dm.round}")
            for actor in actors:
                play_turn(dm, actor)

            if dm.round % 5 == 4:
                logger.warning("Ask for structured affinity changes now.")

            for todo in dm.end_of_round():
                logger.success(f"TODO completed: {todo.title}")

            if dm.scenario_complete():
                logger.info(
                    f"Scenario complete after {dm.round} rounds "
                    f"({len(dm.completed_todos())} tasks done)."
                )
                break

            for name, state_shm in actor_state_shms.items():
                update_app(shm=state_shm, dm=dm, actor=dm.actors[name])

        except KeyboardInterrupt:
            logger.game("Game ends.")
            for shm in actor_state_shms.values():
                shm.cleanup()
            break


if __name__ == "__main__":
    main()
