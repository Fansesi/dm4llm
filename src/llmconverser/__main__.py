from loguru import logger

from llmconverser import (
    tools,  # noqa: F401  (importing registers tools with TM)
)
from llmconverser.actor import create_actors
from llmconverser.conditions import CarriesCheck, Condition, ItemStateCheck
from llmconverser.dm import initialize_dungeon_master
from llmconverser.todos import Todo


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
    # Initialization
    maya, elias = create_actors()
    dm = initialize_dungeon_master()

    dm.register_actor(maya)
    dm.register_actor(elias)
    setup_scenario(dm)

    # gameplay loop: one full actor pass per round, then the DM verifies tasks
    while True:
        try:
            # DM - Maya - DM - Elias
            maya.answer_tool(dm.compose_for_tool_call(maya), dm)
            elias.answer_tool(dm.compose_for_tool_call(elias), dm)

            for todo in dm.end_of_round():
                logger.info(f"TODO completed: {todo.title}")

            if dm.scenario_complete():
                logger.info(
                    f"Scenario complete after {dm.round} rounds "
                    f"({len(dm.completed_todos())} tasks done)."
                )
                break

        except KeyboardInterrupt:
            break


if __name__ == "__main__":
    main()
