from loguru import logger

from llmconverser.actor import Actor
from llmconverser.structures import Map, Room, initialize_map


class DungeonMaster:
    """Responsible for preparing creating queries for LLMs that involve rooms,
    odd situations etc."""

    def __init__(self, map: Map):
        self.map = map

    def compose_for_structured_answer(self, actor: Actor):
        """Compose a query based on the location, its surroundings etc. for
        actors to response in JSON structured way."""
        room = self.map.get_room(*actor.location)
        if room:
            logger.error(
                f"Problem locating actor: {actor.location} is not valid."
            )
        

    def compose_for_tool_call(self, actor: Actor):
        """Compose a query based on the location, its surroundings etc. for
        actors to their own tool call schema."""
        raise NotImplementedError

    def explain_room(self, room: Room) -> str:
        explanation = (
            f"""You enter to {room.name}. There are a few items around you:\n"""
        )
        for item in room.includes:
            explanation += f"- {item.id}: {item.desc}\n"

        return explanation

    def explain_event() -> str:
        raise NotImplementedError


def initialize_dungeon_master():
    return DungeonMaster(map=initialize_map())
