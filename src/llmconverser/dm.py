from loguru import logger

from llmconverser.actor import Actor
from llmconverser.structures import ItemState, Map, Room, initialize_map


class DungeonMaster:
    """Responsible for preparing creating queries for LLMs that involve rooms,
    odd situations etc."""

    def __init__(self, map: Map):
        self.map = map
        self.actors: dict[str, Actor] = {}
        self.item_states: dict[str, ItemState] = {}
        self.transcript: list[dict] = []
        self.internal_log: list[dict] = []

    def compose_for_structured_answer(self, actor: Actor) -> str:
        """Compose a query based on the location, its surroundings etc. for
        actors to respond in a structured JSON way."""
        room = self.map.get_room(*actor.location)
        if room is None:
            logger.error(
                f"Problem locating actor: {actor.location} is not valid."
            )
            return ""
        return (
            self.describe_surroundings(actor)
            + "\nAnswer in JSON with your thoughts, your spoken dialogue and "
            "how your affinity toward the other crew member changed."
        )

    def compose_for_tool_call(self, actor: Actor) -> str:
        """Compose a prompt inviting an actor to decide and act via tools."""
        if self.map.get_room(*actor.location) is None:
            logger.error(
                f"Problem locating actor: {actor.location} is not valid."
            )
            return "You are lost and cannot determine your location."

        parts = [
            f"You are {actor.name}. Your current affinity toward the other "
            f"crew member is {actor.affinity}.",
            self.describe_surroundings(actor),
            self._inventory_summary(actor),
            "Decide what to do next and act using one of the available tools.",
        ]
        return "\n".join(parts)

    def _inventory_summary(self, actor: Actor) -> str:
        items = list(actor.inventory.items.values())
        if not items:
            return "You are carrying nothing."
        lines = ["You are carrying:"]
        lines += [f"- {it.id}: {it.desc}" for it in items]
        return "\n".join(lines)

    def register_actor(self, actor: Actor, location=None) -> None:
        """Add an actor to the world and place them in their current room."""
        if location is not None:
            actor.location = location
        self.actors[actor.name.lower()] = actor
        room = self.map.get_room(*actor.location)
        if room is not None and actor not in room.people:
            room.people.append(actor)

    def resolve_actor(self, character_id: str) -> Actor | None:
        """Look up a crew member by name (case-insensitive)."""
        return self.actors.get((character_id or "").lower())

    def actor_names(self) -> list[str]:
        """Names of all crew members currently in the world."""
        return [actor.name for actor in self.actors.values()]

    def item_state(self, item_id: str) -> ItemState:
        """Return the persistent world state of an item, creating it on demand."""
        state = self.item_states.get(item_id)
        if state is None:
            state = ItemState()
            self.item_states[item_id] = state
        return state

    def record_speech(self, actor: Actor, dialogue: str) -> dict:
        """Record something said out loud so it is heard across the world."""
        entry = {"speaker": actor.name, "dialogue": dialogue}
        self.transcript.append(entry)
        return entry

    def record_internal(
        self, actor: Actor, thought: str, affinity_delta: int
    ) -> dict:
        """Record a private thought plus the actor's resulting affinity."""
        entry = {
            "actor": actor.name,
            "thought": thought,
            "affinity_delta": affinity_delta,
            "affinity": actor.affinity,
        }
        self.internal_log.append(entry)
        return entry

    def describe_surroundings(self, actor: Actor) -> str:
        """Describe the actor's current room, its items, company and exits."""
        room = self.map.get_room(*actor.location)
        if room is None:
            return "You are lost and cannot determine your location."

        lines = [f"You are in the {room.name} ({room.id})."]
        if room.includes:
            lines.append("You notice the following items here:")
            lines += [f"- {it.id}: {it.desc}" for it in room.includes]
        else:
            lines.append("There are no items in this room.")

        others = [a for a in room.people if a is not actor]
        if others:
            lines.append(
                "Present with you: " + ", ".join(a.name for a in others) + "."
            )
        else:
            lines.append("You are alone in this room.")

        reachable = [
            self.map.get_room(*coord)
            for coord in self.map.neighbors(*actor.location)
        ]
        if reachable:
            lines.append("Doorways lead to these neighbouring rooms:")
            lines += [
                f"- {r.name} ({r.id})" for r in reachable if r is not None
            ]
        return "\n".join(lines)

    def move_actor(self, actor: Actor, room_id: str) -> str:
        """Walk an actor into an adjacent room; returns a narrative for them."""
        target = self.map.coord_of(room_id)
        if target is None:
            return (
                f"There is no room with the id '{room_id}'.\n"
                + self._reachable_hint(actor)
            )

        if target == actor.location:
            room = self.map.get_room(*target)
            return f"You are already in the {room.name}."

        current_x, current_y = actor.location
        if abs(target[0] - current_x) + abs(target[1] - current_y) != 1:
            return (
                "That room is not directly connected to where you are.\n"
                + self._reachable_hint(actor)
            )

        old_room = self.map.get_room(current_x, current_y)
        new_room = self.map.get_room(*target)
        if old_room is not None and actor in old_room.people:
            old_room.people.remove(actor)
        actor.location = target
        if new_room is not None and actor not in new_room.people:
            new_room.people.append(actor)
        return (
            f"You walk through the doorway into {new_room.name}.\n"
            + self.explain_room(new_room)
        )

    def _reachable_hint(self, actor: Actor) -> str:
        reachable = [
            self.map.get_room(*coord)
            for coord in self.map.neighbors(*actor.location)
        ]
        if not reachable:
            return "There is nowhere you can move from here."
        lines = ["You can reach these neighbouring rooms:"]
        lines += [f"- {r.name} ({r.id})" for r in reachable if r is not None]
        return "\n".join(lines)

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
