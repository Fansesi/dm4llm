import random

from loguru import logger

from dm4llm.actor import Actor
from dm4llm.models.grid import (
    cells_within_reach,
    default_cell,
    effective_item_cell,
    passage_cells,
    shortest_path,
)
from dm4llm.models.objectives import Todo, TodoStatus, evaluate
from dm4llm.models.primitives import ItemState
from dm4llm.models.world import Event, Item, Map, Room


def _format_action(tool_name: str, arguments: dict) -> str:
    """Render a generic tool call as a bare, readable signature."""
    if not arguments:
        return f"{tool_name}()"
    params = ", ".join(f"{key}={value!r}" for key, value in arguments.items())
    return f"{tool_name}({params})"


def _step_count(count: int) -> str:
    return f"{count} step" if count == 1 else f"{count} steps"


class DungeonMaster:
    """Responsible for preparing creating queries for LLMs that involve rooms,
    odd situations etc."""

    def __init__(self, map: Map, grid_movement: bool = True):
        self.map = map
        self.grid_movement = grid_movement
        self.actors: dict[str, Actor] = {}
        self.todos: dict[str, Todo] = {}
        self.item_states: dict[str, ItemState] = {}
        self.events: list[Event] = []
        # Event state is runtime state: scenario files contain event
        # definitions, not which actors have already received them.
        self._active_events: set[int] = set()
        self._shown_events: set[tuple[int, str]] = set()
        self._shown_event_turns: set[tuple[int, str, int, int]] = set()
        self._event_todos_created: set[int] = set()
        self.transcript: list[dict] = []
        self.internal_log: list[dict] = []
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
        if self.grid_movement:
            parts.append(self._desc_movement(actor))

        occurring_events = self._check_events(actor)
        for event in occurring_events:
            parts.append(event.desc)
            self._create_event_todos(event)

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

    def _check_events(self, actor: Actor | str | None = None) -> list[Event]:
        """Return events currently visible to ``actor``.

        Time triggers are checked against the current day/round. Condition
        triggers are live and are checked every time a prompt is composed.
        Events with ``show_until_condition`` become active when their trigger
        fires and remain active until their stopping condition is satisfied.
        """
        actor_name = None
        if actor is not None:
            actor_name = actor.name if isinstance(actor, Actor) else actor
            actor_name = (actor_name or "").lower()

        result: list[Event] = []
        for event in self.events:
            key = id(event)
            trigger = self._event_triggered(event)

            if event.show_until_condition is not None:
                if key not in self._active_events and trigger:
                    self._active_events.add(key)
                if key not in self._active_events:
                    continue
                if evaluate(event.show_until_condition, self):
                    self._active_events.discard(key)
                    continue
            elif not trigger:
                continue

            if actor_name is not None:
                if (
                    event.actor is not None
                    and event.actor.lower() != actor_name
                ):
                    continue
                repeats_until_condition = event.show_until_condition is not None
                if (
                    event.only_once
                    and not repeats_until_condition
                    and (key, actor_name) in self._shown_events
                ):
                    continue
                if (not event.only_once or repeats_until_condition) and (
                    key,
                    actor_name,
                    self.day,
                    self.round,
                ) in self._shown_event_turns:
                    continue

                if event.only_once and not repeats_until_condition:
                    self._shown_events.add((key, actor_name))
                else:
                    self._shown_event_turns.add(
                        (key, actor_name, self.day, self.round)
                    )
            result.append(event)
        return result

    def _event_triggered(self, event: Event) -> bool:
        """Whether an event's initial time or condition trigger is active."""
        if event.condition is not None:
            return evaluate(event.condition, self)
        if event.at_day is not None and event.at_day != self.day:
            return False
        return event.at_round is None or event.at_round == self.round

    def _create_event_todos(self, event: Event) -> None:
        """Create an event's todos once, even for an event shown to many actors."""
        key = id(event)
        if not event.new_todos or key in self._event_todos_created:
            return
        for todo in event.new_todos:
            self.assign_todo(todo)
        self._event_todos_created.add(key)

    def _desc_actor_status(self, actor: Actor):
        """Describe the actor health and hunger status."""
        return f"You have {actor.health} health and your hunger is at {actor.hunger}.\n"

    def _desc_movement(self, actor: Actor) -> str:
        """Remind the actor of its movement budget."""
        return (
            f"You may take up to {actor.max_steps} movement step(s) per turn "
            f"({actor.steps_left} left). Moving to an orthogonal neighbouring "
            "cell costs 1 step."
        )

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

        room = self.map.get_room(*actor.location)
        if room is not None:
            if not self.grid_movement:
                actor.cell = None
            elif actor.cell is None:
                actor.cell = default_cell(room)
            else:
                x, y = actor.cell
                if not (0 <= x < room.grid[0] and 0 <= y < room.grid[1]):
                    raise ValueError(
                        f"{actor.name}: cell {actor.cell} is outside the "
                        f"{room.grid[0]}x{room.grid[1]} grid of {room.id}."
                    )

        self.actors[actor.name.lower()] = actor

    def resolve_actor(self, character_id: str) -> Actor | None:
        """Look up a crew member by name (case-insensitive)."""
        return self.actors.get((character_id or "").lower())

    def actor_cell(self, actor: Actor) -> tuple[int, int] | None:
        """The actor's current fine-grid cell, or the room center fallback."""
        room = self.map.get_room(*actor.location)
        if room is None:
            return None
        if actor.cell is not None:
            x, y = actor.cell
            if 0 <= x < room.grid[0] and 0 <= y < room.grid[1]:
                return actor.cell
        return default_cell(room)

    def item_cell(self, item: Item, room: Room) -> tuple[int, int]:
        """The item's bottom-left-relative cell, or the room center fallback."""
        return effective_item_cell(item, room)

    def actors_within_reach(self, first: Actor, second: Actor) -> bool:
        """Whether two actors are close enough to interact physically."""
        if first is second or first.location != second.location:
            return first is second
        if not self.grid_movement:
            return True
        first_cell = self.actor_cell(first)
        second_cell = self.actor_cell(second)
        return (
            first_cell is not None
            and second_cell is not None
            and cells_within_reach(first_cell, second_cell)
        )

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
        unknown = [
            name for name in todo.assigned_to if name.lower() not in self.actors
        ]
        if unknown:
            raise ValueError(
                f"Cannot assign TODO '{todo.id}' to unknown actor "
                f"'{', '.join(unknown)}'. Known actors: {self.actor_names()}."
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
        name = (name or "").lower()
        return [
            todo
            for todo in self.todos.values()
            if any(assignee.lower() == name for assignee in todo.assigned_to)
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
                for assignee in todo.assigned_to:
                    self._push_feedback(assignee, f"Completed: {todo.title}.")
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
        if room is None:
            return "You are lost and cannot make out your surroundings."

        lines = []
        if room.includes:
            lines.append("You notice the following items here:")
            for item in room.includes:
                if self.grid_movement:
                    cell = self.item_cell(item, room)
                    lines.append(
                        f"- {item.id} at cell ({cell[0]}, {cell[1]}): "
                        f"{item.desc}"
                    )
                else:
                    lines.append(f"- {item.id}: {item.desc}")
            if self.grid_movement:
                lines.append(
                    "You can interact with an item from its cell or an "
                    "immediately neighbouring cell."
                )
        else:
            lines.append("There are no items in this room.")

        return "\n".join(lines)

    def room_enter(self, actor: Actor) -> str:
        """Describe the actor's current room, its items, company and exits."""
        room = self.map.get_room(*actor.location)
        if room is None:
            return "You are lost and cannot determine your location."

        lines = [f"You are in the {room.name} ({room.id})."]
        if self.grid_movement:
            cell = self.actor_cell(actor)
            if cell is not None:
                lines.append(
                    f"You are standing at cell ({cell[0]}, {cell[1]}) of this "
                    f"room's {room.grid[0]}x{room.grid[1]} grid "
                    "(x from the left wall, y from the bottom wall)."
                )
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

        doorways = self._doorway_lines(actor)
        if doorways:
            lines.append("Doorways lead to these neighbouring rooms:")
            lines += doorways
        return "\n".join(lines)

    def _doorway_lines(self, actor: Actor) -> list[str]:
        """Describe each reachable neighbouring room and its door cells."""
        lines: list[str] = []
        for coord in self.map.neighbors(*actor.location):
            room = self.map.get_room(*coord)
            if room is None:
                continue
            if self.grid_movement:
                pair = passage_cells(self.map, actor.location, coord)
                if pair is not None:
                    (exit_x, exit_y), (entry_x, entry_y) = pair
                    lines.append(
                        f"- {room.name} ({room.id}): door at cell "
                        f"({exit_x}, {exit_y}) here, entering at "
                        f"({entry_x}, {entry_y})."
                    )
                    continue
            lines.append(f"- {room.name} ({room.id})")
        return lines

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
        actor.cell = default_cell(new_room) if self.grid_movement else None
        return (
            f"You walk through the doorway into {new_room.name}.\n"
            + self.explain_room(new_room)
        )

    def move_actor_to_cell(
        self,
        actor: Actor,
        x: int | None = None,
        y: int | None = None,
        room_id: str | None = None,
    ) -> str:
        """Walk an actor to a fine-grid cell, through doors, up to its budget.

        Omitting the cell (``x`` and ``y``) targets the door entry cell of a
        neighbouring ``room_id``, so an actor can leave a room without knowing
        the neighbour's grid.
        """
        current_room = self.map.get_room(*actor.location)
        if current_room is None:
            return "You are lost and cannot determine your location."

        target_coord = actor.location
        neighbour_coord: tuple[int, int] | None = None
        if room_id:
            coord = self.map.coord_of(room_id)
            if coord is None:
                return (
                    f"There is no room with the id '{room_id}'.\n"
                    + self._reachable_hint(actor)
                )
            if coord != actor.location:
                if coord not in self.map.neighbors(*actor.location):
                    return (
                        f"The {room_id} is not a directly connected "
                        "neighbouring room, so you cannot reach it from here."
                        "\n" + self._reachable_hint(actor)
                    )
                neighbour_coord = coord
                target_coord = coord

        if (x is None) != (y is None):
            return (
                "Give both x and y to pick a cell, or neither of them to walk "
                "through the door of a neighbouring room."
            )

        if x is None or y is None:
            if neighbour_coord is None:
                return (
                    "Give the destination cell as x and y (counted from the "
                    "room's bottom-left corner), or name a directly connected "
                    "neighbouring room to walk through its door."
                )
            pair = passage_cells(self.map, actor.location, neighbour_coord)
            if pair is None:
                return (
                    "There is no door between you and that room.\n"
                    + self._reachable_hint(actor)
                )
            _, (x, y) = pair

        target_room = self.map.get_room(*target_coord)
        if target_room is None:
            return "That destination does not exist."

        width, height = target_room.grid[0], target_room.grid[1]
        if not (0 <= x < width and 0 <= y < height):
            return (
                f"The {target_room.name} grid is {width}x{height}; cell "
                f"({x}, {y}) is outside it. Coordinates start at (0, 0) in "
                "the bottom-left corner."
            )

        start_cell = self.actor_cell(actor)
        if start_cell is None:
            return "You are lost and cannot determine your location."

        if target_coord == actor.location and (x, y) == start_cell:
            return (
                f"You are already at cell ({x}, {y}) in the {target_room.name}."
            )

        if actor.steps_left <= 0:
            return "You have no movement steps left this turn."

        path = shortest_path(
            self.map,
            (actor.location, start_cell),
            (target_coord, (x, y)),
            allowed_rooms={actor.location, target_coord},
        )
        if path is None:
            return (
                "There is no walkable path from here to that cell: walls and "
                "closed edges block the way.\n" + self._reachable_hint(actor)
            )

        total_steps = len(path) - 1
        steps = min(total_steps, actor.steps_left)
        actor.steps_left -= steps
        actor.location, actor.cell = path[steps]
        remaining = total_steps - steps

        arrived_room = self.map.get_room(*actor.location)
        arrived_cell = actor.cell
        if remaining == 0:
            result = (
                f"You move {_step_count(steps)} to cell "
                f"({arrived_cell[0]}, {arrived_cell[1]}) in the "
                f"{arrived_room.name}."
            )
        else:
            result = (
                f"You move {_step_count(steps)} and stop at cell "
                f"({arrived_cell[0]}, {arrived_cell[1]}) in the "
                f"{arrived_room.name}. {_step_count(remaining)} still to go to "
                f"reach ({x}, {y}) in the {target_room.name}."
            )

        return "\n".join(
            [result, self.room_enter(actor), self.desc_surroundings(actor)]
        )

    def _reachable_hint(self, actor: Actor) -> str:
        doorways = self._doorway_lines(actor)
        if not doorways:
            return "There is nowhere you can move from here."
        lines = ["You can reach these neighbouring rooms:"]
        lines += doorways
        return "\n".join(lines)

    def explain_room(self, room: Room) -> str:
        explanation = (
            f"""You enter to {room.name}. There are a few items around you:\n"""
        )
        for item in room.includes:
            if self.grid_movement:
                cell = self.item_cell(item, room)
                explanation += (
                    f"- {item.id} at cell ({cell[0]}, {cell[1]}): {item.desc}\n"
                )
            else:
                explanation += f"- {item.id}: {item.desc}\n"

        return explanation
