from llmconverser.actor import Actor
from llmconverser.structures import Map, initialize_map


class DungeonMaster:
    """Responsible for preparing creating queries for LLMs that involve rooms,
    odd situations etc."""

    def __init__(self, map: Map):
        self.map = map

    def compose_for_structured_answer(self, actor: Actor):
        """Compose a query based on the location, its surroundings etc. for
        actors to response in JSON structured way."""
        

    def compose_for_tool_call(self, actor: Actor):
        """Compose a query based on the location, its surroundings etc. for
        actors to their own tool call schema."""


def initialize_dungeon_master():
    return DungeonMaster(map=initialize_map())
