from llmconverser import (
    tools,  # noqa: F401  (importing registers tools with TM)
)
from llmconverser.actor import create_actors
from llmconverser.dm import initialize_dungeon_master


def main():
    # Initialization
    maya, elias = create_actors()
    dm = initialize_dungeon_master()

    dm.register_actor(maya)
    dm.register_actor(elias)

    # gameplay loop:
    while True:
        try:
            # DM - Maya - DM - Elias
            maya.answer_tool(dm.compose_for_tool_call(maya), dm)
            elias.answer_tool(dm.compose_for_tool_call(elias), dm)

        except KeyboardInterrupt:
            break


if __name__ == "__main__":
    main()
