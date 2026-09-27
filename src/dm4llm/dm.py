import random

from loguru import logger

from dm4llm.actor import Actor
from dm4llm.models.objectives import Todo, TodoStatus, evaluate
from dm4llm.models.primitives import ItemState
from dm4llm.models.world import Item, Map, Room


def _format_action(tool_name: str, arguments: dict) -> str:
    """Render a generic tool call as a bare, readable signature."""
    if not arguments:
        return f"{tool_name}()"
    params = ", ".join(f"{key}={value!r}" for key, value in arguments.items())
    return f"{tool_name}({params})"


class DungeonMaster:
    """Responsible for preparing creating queries for LLMs that involve rooms,
    odd situations etc."""

    def __init__(self, map: Map):
        self.map = map
        self.actors: dict[str, Actor] = {}
        self.item_states: dict[str, ItemState] = {}
        self.transcript: list[dict] = []
        self.internal_log: list[dict] = []
        self.todos: dict[str, Todo] = {}
        self.day = 1
        self.round = 1

        self._pending_feedback: dict[str, list[str]] = {}
        # Most recent observable action per actor: name -> (tool, arguments).
        self.last_actions: dict[str, tuple[str, dict]] = {}
        # Actors currently hiding: name -> id of the item concealing them.
        self.hidden: dict[str, str] = {}
        # Queued perception messages (heard shouts, noticed thefts).
        self.notices: dict[str, list[str]] = {}
        # Injectable RNG so tests can make skill rolls deterministic.
        self.rng = random.Random()

    def compose_for_structured_answer(self, actor: Actor) -> str:
        """Compose a query based on the location, its surroundings etc. for
        actors to respond in a structured JSON way."""
        # TODO(burak): not sure if I'll keep this structured answer logic
        room = self.map.get_room(*actor.location)
        if room is None:
            logger.error(
                f"Problem locating actor: {actor.location} is not valid."
            )
            return ""
        return (
            # TODO(burak): this needs to be changed, we are constantly giving
            # the same prompt over and over again.
            self.room_enter(actor)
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
            self._desc_day_and_time(),
            # self._desc_actor_status(),
            self._desc_inventory_summary(actor),
            self.room_enter(actor),
        ]

        notices = self.consume_notices(actor.name)
        if notices:
            parts.append("You also notice:")
            parts += [f"- {message}" for message in notices]

        feedback = self.consume_feedback(actor.name)
        if feedback:
            parts.append("Latest update:")
            parts += [f"- {message}" for message in feedback]

        parts.append("Your current tasks:\n" + self.describe_todos(actor))

        parts.append(
            "Decide what to do next and act using one of the available tools."
        )
        return "\n".join(parts)

    def _desc_actor_status(self, actor: Actor):
        """Describe the actor health and hunger status."""
        return f"You have {actor.health} health and your hunger is at {actor.hunger}.\n"

    def _desc_day_and_time(self):
        """Describe the current time and day. Also, remind the night"""
        base = f"It is Day {self.day} and Round {self.round}. "
        if self.round > 15:
            base += (
                "You should probably go to sleep, or bad things will happen..."
            )
        return base

    def _desc_inventory_summary(self, actor: Actor) -> str:
        items = list(actor.inventory.items.values())
        if not items:
            return "You are carrying nothing."
        lines = ["You are carrying:"]
        lines += [f"- {it.id}: {it.desc}" for it in items]
        return "\n".join(lines)

    def register_actor(self, actor: Actor, location=None) -> None:
        """Add an actor to the world at their current (or given) location."""
        if location is not None:
            actor.location = location
        self.actors[actor.name.lower()] = actor

    def resolve_actor(self, character_id: str) -> Actor | None:
        """Look up a crew member by name (case-insensitive)."""
        return self.actors.get((character_id or "").lower())

    def actors_in(self, room_id: str) -> list[Actor]:
        """Actors currently standing in the given room.

        Hidden actors are deliberately left out so nobody can see them.
        """
        coord = self.map.coord_of(room_id)
        if coord is None:
            return []
        return [
            actor
            for actor in self.actors.values()
            if actor.location == coord
            and (actor.name or "").lower() not in self.hidden
        ]

    def actor_names(self) -> list[str]:
        """Names of all crew members currently in the world."""
        return [actor.name for actor in self.actors.values()]

    # --- TODO lifecycle (owned by the DM, actors may only inspect) ---

    def assign_todo(self, todo: Todo) -> Todo:
        """Register a task for an actor, validating the actor and task id.

        The ending condition is a typed Condition, so it is already validated
        when the Todo is constructed.
        """
        if todo.assigned_to.lower() not in self.actors:
            raise ValueError(
                f"Cannot assign TODO '{todo.id}' to unknown actor "
                f"'{todo.assigned_to}'. Known actors: {self.actor_names()}."
            )
        if todo.id in self.todos:
            raise ValueError(f"A TODO with id '{todo.id}' is already assigned.")
        self.todos[todo.id] = todo
        return todo

    def get_todo(self, todo_id: str) -> Todo | None:
        """Look up a task by its id."""
        return self.todos.get(todo_id)

    def todos_for(self, actor) -> list[Todo]:
        """All tasks assigned to an actor (given as an Actor or a name)."""
        name = actor.name if isinstance(actor, Actor) else actor
        return [
            todo
            for todo in self.todos.values()
            if todo.assigned_to.lower() == (name or "").lower()
        ]

    def open_todos(self) -> list[Todo]:
        """Tasks that have not been completed yet."""
        return [
            todo
            for todo in self.todos.values()
            if todo.status == TodoStatus.OPEN
        ]

    def completed_todos(self) -> list[Todo]:
        """Tasks that have been verified as complete by the DM."""
        return [
            todo
            for todo in self.todos.values()
            if todo.status == TodoStatus.DONE
        ]

    def scenario_complete(self) -> bool:
        """True when every required task is done (vacuously true if none)."""
        return all(
            todo.status == TodoStatus.DONE
            for todo in self.todos.values()
            if todo.required
        )

    def todo_satisfied(self, todo: Todo) -> bool:
        """Live check of a task's ending condition."""
        return evaluate(todo.condition, self)

    def end_of_round(self) -> list[Todo]:
        """Mark now-satisfied open tasks as done."""
        completed: list[Todo] = []
        for todo in self.open_todos():
            if self.todo_satisfied(todo):
                todo.status = TodoStatus.DONE
                todo.completed_at_round = self.round
                completed.append(todo)
                self._push_feedback(
                    todo.assigned_to, f"Completed: {todo.title}."
                )
        return completed

    def _push_feedback(self, actor_name: str, message: str) -> None:
        key = (actor_name or "").lower()
        self._pending_feedback.setdefault(key, []).append(message)

    def pending_feedback(self, actor_name: str) -> list[str]:
        """Unread completion updates queued for an actor."""
        return list(self._pending_feedback.get((actor_name or "").lower(), []))

    def consume_feedback(self, actor_name: str) -> list[str]:
        """Return and clear queued completion updates for an actor."""
        key = (actor_name or "").lower()
        return self._pending_feedback.pop(key, [])

    def describe_todos(self, actor: Actor) -> str:
        """Human-readable list of an actor's tasks (tools + prompts)."""
        todos = self.todos_for(actor)
        if not todos:
            return "No tasks are assigned to you."
        lines = []
        for todo in sorted(todos, key=lambda t: (not t.required, t.id)):
            kind = "required" if todo.required else "optional"
            lines.append(
                f"- [{todo.status.value}] {todo.id}: {todo.title} ({kind})"
            )
        return "\n".join(lines)

    def describe_todo(self, todo: Todo) -> str:
        """Full detail for a single task."""
        kind = "required" if todo.required else "optional"
        lines = [
            f"Task: {todo.id}",
            f"Title: {todo.title}",
            f"Status: {todo.status.value}",
            f"Type: {kind}",
        ]
        if todo.description:
            lines.append(f"Details: {todo.description}")
        if todo.completed_at_round is not None:
            lines.append(f"Completed at round {todo.completed_at_round}")
        return "\n".join(lines)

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

    def record_action(
        self, actor: Actor, tool_name: str, arguments: dict
    ) -> None:
        """Remember an actor's most recent observable action.

        Only the tool call itself (name plus arguments) is kept, never its
        result, so co-located actors can witness what was done without
        learning how it turned out. Private tools are filtered out before
        this is ever called.
        """
        self.last_actions[(actor.name or "").lower()] = (
            tool_name,
            dict(arguments),
        )

    def last_action_of(self, actor) -> tuple[str, dict] | None:
        """The most recent observable action of an actor (Actor or name)."""
        name = actor.name if isinstance(actor, Actor) else actor
        return self.last_actions.get((name or "").lower())

    # --- Concealment (hiding) ---

    def is_hidden(self, actor: Actor) -> bool:
        """Whether the actor is currently hidden."""
        return (actor.name or "").lower() in self.hidden

    def hidden_item(self, actor: Actor) -> str | None:
        """Id of the item concealing the actor, if any."""
        return self.hidden.get((actor.name or "").lower())

    def emerge(self, actor: Actor) -> None:
        """Bring a hidden actor back into the open, if they were hiding."""
        self.hidden.pop((actor.name or "").lower(), None)

    def hide(self, actor: Actor, item: Item) -> str:
        """Conceal an actor inside or under a hidable item."""
        self.hidden[(actor.name or "").lower()] = item.id
        return f"You slip into the {item.name} and go still, hidden from sight."

    def occupants_of(self, item_id: str) -> list[Actor]:
        """Actors currently hidden inside or under an item."""
        return [
            actor
            for key, hidden_in in self.hidden.items()
            for actor in (self.actors.get(key),)
            if hidden_in == item_id and actor is not None
        ]

    def reveal_occupants(self, item_id: str) -> list[Actor]:
        """Uncover everyone hiding in an item and return them."""
        found = self.occupants_of(item_id)
        for actor in found:
            self.emerge(actor)
        return found

    def _hidden_label(self, actor: Actor) -> str:
        item_id = self.hidden_item(actor)
        room = self.map.get_room(*actor.location)
        if room is not None and item_id is not None:
            for present in room.includes:
                if present.id == item_id:
                    return present.name
        return item_id or "surroundings"

    # --- Voice, perception and skill rolls ---

    def notice(self, actor, message: str) -> None:
        """Queue a perception message for an actor (Actor or name)."""
        name = actor.name if isinstance(actor, Actor) else actor
        self.notices.setdefault((name or "").lower(), []).append(message)

    def consume_notices(self, actor_name: str) -> list[str]:
        """Return and clear queued perception messages for an actor."""
        return self.notices.pop((actor_name or "").lower(), [])

    def attr_check(self, actor: Actor, skill: str, dc: int) -> tuple[bool, str]:
        """Roll a skill plus a d20 against a difficulty class.

        Returns (succeeded, readable detail). The RNG is injectable through
        ``self.rng`` so tests can make the outcome deterministic.
        """
        value = getattr(actor.skills, skill)
        roll = self.rng.randint(1, 20)
        total = value + roll
        return (
            total >= dc,
            f"{skill} {value} + d20 {roll} = {total} vs DC {dc}",
        )

    def shout(self, actor: Actor, dialogue: str) -> str:
        """Shout a line heard in the current and neighbouring rooms."""
        room = self.map.get_room(*actor.location)
        if room is None:
            return "You shout, but you are lost and only silence answers."
        self.transcript.append(
            {"speaker": actor.name, "dialogue": dialogue, "mode": "shout"}
        )
        for listener in self._shout_listeners(actor):
            self.notice(
                listener, self._shout_line(actor, room, dialogue, listener)
            )
        return f'You shout: "{dialogue}"'

    def _shout_listeners(self, actor: Actor) -> list[Actor]:
        coords = {actor.location}
        coords.update(self.map.neighbors(*actor.location))
        return [
            other
            for other in self.actors.values()
            if other is not actor and other.location in coords
        ]

    def _shout_line(
        self, speaker: Actor, room: Room, dialogue: str, listener: Actor
    ) -> str:
        wisdom = listener.skills.wisdom
        if wisdom >= 15:
            return f'{speaker.name} shouts from the {room.name}: "{dialogue}"'
        if wisdom >= 12:
            return f'{speaker.name} shouts: "{dialogue}"'
        return f'Someone shouts from a nearby room: "{dialogue}"'

    def peek(self, actor: Actor, room_id: str) -> str:
        """Secretly watch an adjacent room without being seen."""
        coord = self.map.coord_of(room_id)
        if coord is None:
            return (
                f"There is no room with the id '{room_id}'.\n"
                + self._reachable_hint(actor)
            )
        current_x, current_y = actor.location
        if abs(coord[0] - current_x) + abs(coord[1] - current_y) != 1:
            return (
                "You can only peek into a room directly connected to where "
                "you are.\n" + self._reachable_hint(actor)
            )

        room = self.map.get_room(*coord)
        lines = [f"You quietly peek into the {room.name} ({room.id})."]
        others = self.actors_in(room.id)
        if not others:
            lines.append("No one is there.")
            return "\n".join(lines)

        lines.append("You see:")
        for other in others:
            action = self.last_action_of(other)
            if action is None:
                lines.append(f"- {other.name}")
                continue
            tool_name, arguments = action
            lines.append(
                f"- {other.name} (last action: "
                f"{_format_action(tool_name, arguments)})"
            )
        return "\n".join(lines)

    def desc_surroundings(self, actor: Actor):
        room = self.map.get_room(*actor.location)
        lines = []
        if room.includes:
            lines.append("You notice the following items here:")
            lines += [f"- {it.id}: {it.desc}" for it in room.includes]
        else:
            lines.append("There are no items in this room.")

        return "\n".join(lines)

    def room_enter(self, actor: Actor) -> str:
        """Describe the actor's current room, its items, company and exits."""
        room = self.map.get_room(*actor.location)
        if room is None:
            return "You are lost and cannot determine your location."

        lines = [f"You are in the {room.name} ({room.id})."]
        if self.is_hidden(actor):
            lines.append(
                f"You are hidden inside the {self._hidden_label(actor)}."
            )

        others = [a for a in self.actors_in(room.id) if a is not actor]
        if others:
            labels: list[str] = []
            speech: list[str] = []
            for other in others:
                action = self.last_action_of(other)
                if action is None:
                    labels.append(other.name)
                    continue

                tool_name, arguments = action
                if tool_name == "speak":
                    labels.append(other.name)
                    dialogue = arguments.get("dialogue", "")
                    speech.append(f'{other.name} says: "{dialogue}".')
                else:
                    labels.append(
                        f"{other.name} (last action: "
                        f"{_format_action(tool_name, arguments)})"
                    )

            lines.append("Present with you: " + ", ".join(labels) + ".")
            if speech:
                lines.extend(speech)
                lines.append(
                    "(Remember that you may respond with `speak` tool, or just ignore and be on your way.)"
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

        new_room = self.map.get_room(*target)
        actor.location = target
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
