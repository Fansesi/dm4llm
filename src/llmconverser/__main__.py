from loguru import logger

from llmconverser.actor import create_actors
from llmconverser.bridge import (
    create_actor_state_shm,
    initialize_app,  # noqa
    update_app,
)
from llmconverser.dm import DungeonMaster
from llmconverser.models.objectives import (
    CarriesCheck,
    Condition,
    ItemStateCheck,
    Todo,
)
from llmconverser.models.world import initialize_map
from llmconverser.tools import TM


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
        filename = "logs/llmconverser_{time}.log"
        logger.add(filename, format=format_)

    logger.debug("Logger setup completed...")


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
            assigned_to="Maya",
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
            required=True,
            condition=Condition(
                carries=CarriesCheck(actor="elias", item_id="item_flare_gun")
            ),
        )
    )

    dm.assign_todo(
        Todo(
            id="use-hf-transceiver",
            title="Use the hf-transceiver",
            description=(
                "Use the hf-transceiver item in Radio Comms to get information form abroad."
            ),
            assigned_to="elias",
            required=True,
            condition=Condition(
                item_state=ItemStateCheck(
                    item_id="item_hf_transceiver", used=True
                )
            ),
        )
    )

    # dm.assign_todo(
    #     Todo(
    #         id="make-maya-laugh",
    #         title="Make Maya laugh",
    #         description=(
    #             "Make Maya laugh by speaking (maybe some jokes?) or by acting."
    #         ),
    #         assigned_to="elias",
    #         required=True,
    #         condition=Condition(
    #             skills_at_least=SkillsAtLeastCheck(actor="elias", charisma=12)
    #         ),
    #     )
    # )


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

    # Initialization
    maya, elias = create_actors(TM)
    maya.location = (2, 2)
    elias.location = (3, 0)
    map_ = initialize_map()
    dm = DungeonMaster(map_)

    dm.register_actor(maya)
    dm.register_actor(elias)
    setup_scenario(dm)

    # Renderer initialization: one state block per registered actor.
    initialize_app(map_, dm.actors.values())
    actor_state_shms = {
        name: create_actor_state_shm(actor, dm)
        for name, actor in dm.actors.items()
    }

    # Main gameplay loop
    # NOTE(burak): this is not extensible on purpose. Write abstractions later.
    while True:
        try:
            logger.game(f"################ ROUND {dm.round}")
            play_turn(dm, maya)
            play_turn(dm, elias)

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
