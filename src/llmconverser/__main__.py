from loguru import logger

from llmconverser.actor import create_actors
from llmconverser.dm import initialize_dungeon_master
from llmconverser.objectives import (
    CarriesCheck,
    Condition,
    ItemStateCheck,
    Todo,
)
from llmconverser.tools import TM


def setup_logging():
    import sys

    # Define the custom level (severity > 50 ensures highest priority)
    logger.level("GAME", no=60, color="<bold><magenta>", icon="🎮")

    # Add dynamic method logger.game(...) to the logger instance
    logger.__class__.game = lambda self, message, *args, **kwargs: self.opt(
        depth=1
    ).log("GAME", message, *args, **kwargs)

    logger.remove()
    logger.add(
        sys.stderr,
        format="<green>{time:YYYY-MM-DD HH:mm:ss}</green> | <level>{level: <8}</level> | <cyan>{name}</cyan>:<cyan>{function}</cyan>:<cyan>{line}</cyan> - <level>{message}</level>",
    )

    logger.game("Logger setup completed...")


def setup_scenario(dm):
    """Seed the initial world state and assign the example objectives."""
    # The heating is failing when the scenario starts, so fixing it is real work.
    dm.item_state("item_heat_engine").functional = False

    dm.assign_todo(
        Todo(
            id="fix-heat-engine",
            title="Fix the heat engine",
            description=(
                "Restore the heat engine in the Heat Engine Room to working "
                "order so the station stays warm."
            ),
            assigned_to="maya",
            required=True,
            condition=Condition(
                item_state=ItemStateCheck(
                    item_id="item_heat_engine", functional=True
                )
            ),
        )
    )

    dm.assign_todo(
        Todo(
            id="locate-flare-gun",
            title="Recover the flare gun",
            description=(
                "Bring the flare gun from the Airlock Staging area so it can "
                "be used for emergency signalling."
            ),
            assigned_to="elias",
            required=False,
            condition=Condition(
                carries=CarriesCheck(actor="elias", item_id="item_flare_gun")
            ),
        )
    )


def main():
    setup_logging()

    # Initialization
    maya, elias = create_actors(TM)
    dm = initialize_dungeon_master()

    dm.register_actor(maya)
    dm.register_actor(elias)
    setup_scenario(dm)

    # Main gameplay loop
    # NOTE(burak): this is not extensible on purpose. Write abstractions later.
    while True:
        try:
            # DM
            dm_for_maya = dm.compose_for_tool_call(maya)
            logger.game(dm_for_maya)

            # Maya
            maya_tools = maya.answer_tool(dm_for_maya, dm)
            logger.game(maya_tools)

            # DM
            dm_for_elias = dm.compose_for_tool_call(elias)
            logger.game(dm_for_elias)

            # Elias
            elias_tools = elias.answer_tool(dm_for_elias, dm)
            logger.game(elias_tools)

            if dm.round % 5 == 0:
                logger.warning("Ask for structured affinity changes now.")

            for todo in dm.end_of_round():
                logger.info(f"TODO completed: {todo.title}")

            if dm.scenario_complete():
                logger.info(
                    f"Scenario complete after {dm.round} rounds "
                    f"({len(dm.completed_todos())} tasks done)."
                )
                break

        except KeyboardInterrupt:
            logger.game("Game ends.")
            break


if __name__ == "__main__":
    main()
