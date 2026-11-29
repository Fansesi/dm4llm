import argparse
from pathlib import Path

from loguru import logger

from dm4llm.actor import LLMClient
from dm4llm.bridge import (
    RendererSession,
    create_actor_state_shm,
    initialize_app,
    update_app,
)
from dm4llm.dm import DungeonMaster
from dm4llm.models.scenario import Scenario
from dm4llm.tools import TM, configure_movement_tools


def parse_args():
    parser = argparse.ArgumentParser(
        description="Run a dm4llm scenario against the local llama.cpp server."
    )
    parser.add_argument(
        "-s",
        "--scenario",
        required=False,
        default="data/scenario/scenario.json",
        type=Path,
        help="Scenario file to load a scenario.",
    )
    parser.add_argument(
        "-v",
        "--verbosity",
        required=False,
        default="DEBUG",
        help="Verbosity level.",
    )
    parser.add_argument(
        "--disable-renderer",
        action="store_true",
        help="Whether to disable C renderer.",
    )
    parser.add_argument(
        "--no-grid-movement",
        action="store_true",
        help="Move only between rooms instead of between grid cells.",
    )
    args = parser.parse_args()

    if not args.scenario.is_file():
        parser.error(f"scenario file not found: {args.scenario}")

    return args


def setup_logging(level: str = "DEBUG", enable_file_logging: bool = True):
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
        logger.add(filename, format=format_, level=level)

    logger.debug("Logger setup completed...")


def setup_world(
    scenario: Scenario, grid_movement: bool = True
) -> DungeonMaster:
    """Turn persisted scenario state into live runtime state.

    The map and the LLM client are runtime dependencies, not scenario data: the
    map is read from the scenario's ``map_path`` and the client is built here
    (once, shared by every actor) instead of being read from the file.
    """
    configure_movement_tools(grid_movement)
    dm = DungeonMaster(scenario.load_map(), grid_movement=grid_movement)
    client = LLMClient(TM)

    for state in scenario.actors:
        dm.register_actor(state.to_actor(client))

    for todo in scenario.todos:
        dm.assign_todo(todo)

    dm.events = scenario.events

    logger.debug(
        f"World ready: actors={dm.actor_names()}, todos={list(dm.todos)}."
    )
    return dm


def play_turn(dm, actor):
    dm_answer = dm.compose_for_tool_call(actor)
    logger.game(f"ENGINE -> {actor.name} | " + dm_answer)

    actor_tools_answer = actor.answer_tool(dm_answer, dm)
    for tr in actor_tools_answer:
        logger.game(f"{actor.name} -> TOOL | {dm.last_action_of(actor.name)}")
        logger.game(f"TOOL -> {actor.name} | " + tr.get("response"))

    return (dm_answer, actor_tools_answer)


def switch_active_actor(actor_state_shms, dm, previous_name, current_name):
    if previous_name == current_name:
        return

    if previous_name is not None:
        state_shm = actor_state_shms.get(previous_name)
        if state_shm is not None:
            update_app(
                shm=state_shm,
                dm=dm,
                actor=dm.actors[previous_name],
                is_active=False,
            )

    state_shm = actor_state_shms.get(current_name)
    if state_shm is not None:
        update_app(
            shm=state_shm,
            dm=dm,
            actor=dm.actors[current_name],
            is_active=True,
        )


def end_game(actor_state_shms: dict, renderer: RendererSession | None = None):
    logger.game("Game ends.")
    for shm in actor_state_shms.values():
        shm.cleanup()
    if renderer is not None:
        renderer.close()


def main():
    args = parse_args()
    setup_logging(level=args.verbosity.upper())

    # Initialization of the scenario and world
    scenario = Scenario.load(args.scenario)
    dm = setup_world(
        scenario, grid_movement=not args.no_grid_movement
    )
    actors = list(dm.actors.values())
    if scenario.include_tools:
        TM.include_tools(include=scenario.include_tools)
    if scenario.ignore_tools:
        TM.ignore_tools(ignore=scenario.ignore_tools)

    # Renderer initialization: one state block per registered actor.
    actor_state_shms = {}
    renderer: RendererSession | None = None
    active_actor_name = actors[0].name.lower() if actors else None
    if not args.disable_renderer:
        renderer = initialize_app(dm.map, actors)
        actor_state_shms = {
            name: create_actor_state_shm(
                actor, dm, is_active=(name == active_actor_name)
            )
            for name, actor in dm.actors.items()
        }

    # Main gameplay loop
    while True:
        try:
            logger.game(f"◆ ◆ ◆ DAY {dm.day} ◆ ROUND {dm.round} ◆ ◆ ◆")
            for actor in actors:
                if actor.acting_time_left <= 0:
                    actor.acting_time_left = 0
                    next_active_actor = actor.name.lower()
                    switch_active_actor(
                        actor_state_shms,
                        dm,
                        active_actor_name,
                        next_active_actor,
                    )
                    active_actor_name = next_active_actor
                    previous_position = (actor.location, actor.cell)
                    actor.begin_turn()
                    play_turn(dm, actor)
                    if (actor.location, actor.cell) != previous_position:
                        state_shm = actor_state_shms.get(active_actor_name)
                        if state_shm is not None:
                            update_app(
                                shm=state_shm,
                                dm=dm,
                                actor=actor,
                                is_active=True,
                            )

                actor.acting_time_left -= 1

            # Advance the round and check for completed TODOs
            dm.round += 1
            for todo in dm.end_of_round():
                logger.success(f"TODO completed: {todo.title}")

            if dm.scenario_complete():
                logger.info(
                    f"Scenario complete after {dm.round} rounds "
                    f"({len(dm.completed_todos())} tasks done)."
                )
                if renderer is not None:
                    renderer.update_map(dm.map)
                end_game(actor_state_shms, renderer)
                break

            if renderer is not None:
                renderer.update_map(dm.map)

            # note that both dm.round and dm.day start from 1
            if (dm.round - 1) % scenario.turn_per_day == 0:
                dm.round = 1
                dm.day += 1

        except (KeyboardInterrupt, SystemExit):
            end_game(actor_state_shms, renderer)
            break


if __name__ == "__main__":
    main()
