from llmconverser.actor import create_actors
from llmconverser.dm import initialize_dungeon_master


def main():
    # Initialization
    maya, elias = create_actors()
    dm = initialize_dungeon_master()

    # gameplay loop:
    while True:
        try:
            # DM - Maya - DM - Elias
            dm_maya_query = dm.compose_query(maya)
            response = maya.answer(dm_maya_query)

        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
