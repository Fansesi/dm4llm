import inspect
import json
import math
import re
import types
import typing
from collections.abc import Callable
from dataclasses import dataclass
from enum import Enum
from typing import Any, get_args, get_origin, get_type_hints

from loguru import logger

from dm4llm.actor import Actor
from dm4llm.dm import DungeonMaster
from dm4llm.models.grid import cells_within_reach
from dm4llm.models.objectives import describe_unmet
from dm4llm.models.world import Action

# Map Python primitive types to JSON Schema types
TYPE_MAP: dict[type, str] = {
    str: "string",
    int: "integer",
    float: "number",
    bool: "boolean",
    list: "array",
    dict: "object",
}


def _strip_optional(annotation: Any) -> Any:
    """Reduce ``T | None`` to ``T`` so optional parameters keep their type."""
    if get_origin(annotation) in (types.UnionType, typing.Union):
        args = [arg for arg in get_args(annotation) if arg is not type(None)]
        if len(args) == 1:
            return args[0]
    return annotation


@dataclass
class Tool:
    name: str
    description: str
    func: Callable[..., Any]
    parameters_schema: dict[str, Any]
    # Whether other co-located actors can witness this tool call. Perception
    # and inner-state tools set this to False so they stay private.
    observable: bool = True

    def to_schema(self) -> dict[str, Any]:
        """Returns standard OpenAI/llama.cpp function schema."""
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters_schema,
            },
        }

    def __str__(self):
        sig = inspect.signature(self.func)
        prefix = (
            "async def" if inspect.iscoroutinefunction(self.func) else "def"
        )
        name = getattr(self.func, "__name__", repr(self.func))

        return f"{prefix} {name}{sig}:"

    def __call__(self, *args, **kwargs):
        return self.func(*args, **kwargs)


def _parse_docstring_args(docstring: str) -> dict[str, str]:
    """Extract a lightweight Google-style 'Args:' section from a docstring.

    Each argument is documented on its own indented line as 'name: text'.
    Wrapped continuation lines are appended to the current argument. Parsing
    stops at the first non-indented line after the section (e.g. 'Returns:').
    """
    descriptions: dict[str, str] = {}
    if not docstring:
        return descriptions

    lines = docstring.splitlines()
    in_args = False
    current: str | None = None
    for raw in lines:
        stripped = raw.strip()
        if not in_args:
            if stripped == "Args:":
                in_args = True
            continue
        if not stripped:
            continue
        if raw and not raw[0].isspace():
            break

        match = re.match(r"(\w+):\s*(.*)", stripped)
        if match:
            current = match.group(1)
            descriptions[current] = match.group(2)
        elif current is not None:
            descriptions[current] += " " + stripped
    return descriptions


class ToolManager:
    """Tool manager for registering tools and calling them.

    Use as `from import dm4llm.tools import TM` to use already registered tools.
    """

    def __init__(self):
        self._tools: dict[str, Tool] = {}

    def register(
        self,
        name: str | None = None,
        description: str | None = None,
        observable: bool = True,
    ) -> Callable[[Callable], Callable]:
        """Decorator to register a function as an LLM tool.

        Set observable=False for tools whose use must stay invisible to other
        actors (perception, inventory checks, private thoughts).
        """

        def decorator(func: Callable) -> Callable:
            tool_name = name or func.__name__
            docstring = inspect.getdoc(func) or ""
            tool_desc = (description or docstring).strip()
            schema = self._generate_schema(
                func, _parse_docstring_args(docstring)
            )

            tool = Tool(
                name=tool_name,
                description=tool_desc,
                func=func,
                parameters_schema=schema,
                observable=observable,
            )
            self._tools[tool_name] = tool
            return func

        return decorator

    def ignore_tools(self, ignore: list[str]):
        """Ignore the given tools if they exist in the available tools. Warn if
        the list has a tool that is not registered."""
        for tool in ignore:
            try:
                self._tools.pop(tool)
            except KeyError:
                logger.warning(
                    f"Tool {tool} can not be found in the registered tools."
                )

        logger.trace(f"Ignoring the following tools: {ignore}")

    def include_tools(self, include: list[str]):
        """Include the given tools if they exists in the available tools. Warn
        if the list has a tool that is not registered."""
        _selected_tools = {}
        for tool in include:
            _candidate_tool = self._tools.get(tool)
            if not _candidate_tool:
                logger.warning(
                    f"Tool {tool} can not be found in the registered tools."
                )
                continue
            _selected_tools[tool] = _candidate_tool

        self._tools = _selected_tools
        logger.trace(f"Included the following tools: {include}")

    def get_tool(self, name: str) -> Tool | None:
        return self._tools.get(name)

    def get_schemas(self) -> list[dict[str, Any]]:
        """List of schemas ready to pass to llama.cpp / OpenAI API."""
        return [tool.to_schema() for tool in self._tools.values()]

    def present_tools(self) -> str:
        output = ""
        for tool in self._tools.values():
            output += str(tool) + "\n"

        return output

    def get_all_tool_names(self) -> list[str]:
        return list(self._tools.keys())

    def execute_tool_calls(self, tool_calls, actor, dm):
        logger.debug(f"Total requested tool calls: {len(tool_calls)}")
        tool_responses = []
        for tool_call in tool_calls:
            logger.debug(f"Processing tool_call: {tool_call.id}")
            name = tool_call.function.name
            arguments = json.loads(tool_call.function.arguments)
            tool = self.get_tool(name)

            # Any visible action brings a hidden actor back into the open.
            if tool is not None and tool.observable and name != "hide":
                dm.emerge(actor)

            tool_output = self.execute_func(
                name, arguments | {"actor": actor, "dm": dm}
            )

            # Record the action (never its result) so co-located actors can
            # witness it. Private tools such as inner thoughts stay hidden.
            if tool is not None and tool.observable:
                dm.record_action(actor, name, arguments)

            tool_responses.append({"name": name, "response": tool_output})

        return tool_responses

    def execute_func(self, name: str, arguments_json: str | dict) -> Any:
        """Parses arguments and executes the registered tool."""
        if name not in self._tools:
            raise KeyError(f"Tool '{name}' not found.")

        tool = self._tools[name]
        kwargs = (
            json.loads(arguments_json)
            if isinstance(arguments_json, str)
            else dict(arguments_json)
        )
        kwargs = self._coerce_arguments(tool.func, kwargs)
        return tool(**kwargs)

    def _coerce_arguments(
        self, func: Callable, kwargs: dict[str, Any]
    ) -> dict[str, Any]:
        """Coerce incoming JSON values to the tool's annotated parameter types."""
        type_hints = get_type_hints(func)
        coerced = dict(kwargs)
        for key, value in kwargs.items():
            expected = type_hints.get(key)
            if expected is not None:
                coerced[key] = self._coerce_value(value, expected)
        return coerced

    def _coerce_value(self, value: Any, expected: type) -> Any:
        """Map a string/int onto an Enum member when the annotation expects one."""
        if isinstance(expected, type) and issubclass(expected, Enum):
            if isinstance(value, str):
                for member in expected:
                    if member.name == value:
                        return member
                for member in expected:
                    if member.name.lower() == value.lower():
                        return member
                # Leave unmatched values untouched so the tool can explain them.
                return value
            if isinstance(value, int):
                try:
                    return expected(value)
                except ValueError:
                    return value
        return value

    def _generate_schema(
        self, func: Callable, param_descriptions: dict[str, str] | None = None
    ) -> dict[str, Any]:
        """Extracts signature and type annotations to build JSON schema."""
        param_descriptions = param_descriptions or {}
        sig = inspect.signature(func)
        type_hints = get_type_hints(func)

        properties: dict[str, dict[str, Any]] = {}
        required: list[str] = []

        for param_name, param in sig.parameters.items():
            # Skip varargs or kwargs
            if param.kind in (
                inspect.Parameter.VAR_POSITIONAL,
                inspect.Parameter.VAR_KEYWORD,
            ):
                continue

            # NOTE(burak): hardcoding them out of this for now.
            if param_name == "actor" or param_name == "dm":
                continue

            param_type = _strip_optional(type_hints.get(param_name, str))
            if isinstance(param_type, type) and issubclass(param_type, Enum):
                param_meta: dict[str, Any] = {
                    "type": "string",
                    "enum": [member.name for member in param_type],
                }
            else:
                param_meta = {"type": TYPE_MAP.get(param_type, "string")}

            description = param_descriptions.get(param_name)
            if description:
                param_meta["description"] = description

            if param.default is inspect.Parameter.empty:
                required.append(param_name)
            else:
                param_meta["default"] = param.default

            properties[param_name] = param_meta

        schema: dict[str, Any] = {
            "type": "object",
            "properties": properties,
        }
        if required:
            schema["required"] = required

        return schema


# initialize tool manager right away so that we can register tools
TM = ToolManager()


## Internal helpers (not exposed to the LLM)
def _current_room(actor, dm):
    """The room the actor currently stands in, if any."""
    return dm.map.get_room(*actor.location)


def _find_item(item_id, actor, dm):
    """Resolve an item the actor can reach: inventory first, then the room.

    Returns a (item, source) pair, where source is either "inventory" or
    "room". Returns (None, None) when the item is not within reach.
    """
    item = actor.inventory.get(item_id)
    if item is not None:
        return item, "inventory"

    room = _current_room(actor, dm)
    if room is not None:
        for present in room.includes:
            if present.id == item_id:
                return present, "room"

    return None, None


def _item_out_of_reach(item, actor, dm) -> str | None:
    """Refusal when a room item is outside the actor's grid reach."""
    if not dm.grid_movement:
        return None
    room = _current_room(actor, dm)
    if room is None:
        return None
    actor_cell = dm.actor_cell(actor)
    if actor_cell is None:
        return None
    item_cell = dm.item_cell(item, room)
    if cells_within_reach(actor_cell, item_cell):
        return None
    return (
        f"You are at cell ({actor_cell[0]}, {actor_cell[1]}) and the "
        f"{item.name} is at ({item_cell[0]}, {item_cell[1]}). Move to its "
        "cell or an immediately neighbouring cell before interacting with it."
    )


def _actor_out_of_reach(actor, target, dm) -> str | None:
    """Refusal when another actor is not physically close enough."""
    if target.location != actor.location:
        return f"{target.name} is not in the same room as you right now."
    if dm.grid_movement and not dm.actors_within_reach(actor, target):
        return (
            f"{target.name} is too far away. Move to their cell or an "
            "immediately neighbouring cell first."
        )
    return None


def _coerce_action(value):
    """Normalise an Action member, its name or int value into an Action.

    Returns None when the value does not map to a known Action.
    """
    if isinstance(value, Action):
        return value

    if isinstance(value, str):
        wanted = value.strip().upper()
        for member in Action:
            if member.name == wanted:
                return member
        return None

    if isinstance(value, int):
        try:
            return Action(value)
        except ValueError:
            return None

    return None


def _state_summary(state):
    parts = []
    parts.append("powered on" if state.powered_on else "powered off")
    parts.append("open" if state.open else "closed")
    if state.locked:
        parts.append("locked")
    parts.append("in working order" if state.functional else "broken")
    if state.used:
        parts.append("already used")
    return f"It is currently {', '.join(parts)}."


def _declared_action_names(item) -> list[str]:
    """Names of the Action members this item explicitly declares."""
    return [
        member.name
        for member in Action
        if any(info.action & member for info in item.actions)
    ]


def _action_unavailable(item, action: Action) -> str:
    """Refusal for an action the item does not declare at all."""
    name = item.name
    declared = _declared_action_names(item)
    if not declared:
        return (
            f"You try to {action.name} the {name}, but it offers no actions "
            "you can perform on it."
        )
    return (
        f"You cannot {action.name} the {name}: that is not something it "
        "supports. Actions you can perform on it: "
        f"{', '.join(declared)}."
    )


def _action_blocked(item, action: Action, matching, dm) -> str:
    """Refusal for a declared action whose Condition does not hold."""
    name = item.name
    explicit = next(
        (info.failure_message for info in matching if info.failure_message),
        None,
    )
    if explicit:
        return explicit

    reasons: list[str] = []
    for info in matching:
        if info.condition is None:
            continue
        for reason in describe_unmet(info.condition, dm):
            if reason not in reasons:
                reasons.append(reason)

    if not reasons:
        reasons.append("the right conditions are not met yet.")

    detail = "\n".join(f"- {reason}" for reason in reasons)
    return f"You cannot {action.name} the {name} yet.\n{detail}"


def _reveal_hidden(dm, item, base: str) -> str:
    """Append anyone found hiding in a container to a success message."""
    found = dm.reveal_occupants(item.id)
    if not found:
        return base
    names = ", ".join(actor.name for actor in found)
    return f"{base}\nYou find {names} hiding inside!"


def _perform_action(
    item, action: Action, actor, dm, source
) -> tuple[bool, str]:
    """Run the world logic for a single action, returning (succeeded, message).

    A failed action changes nothing, so its additional information is never
    revealed.
    """
    name = item.name
    room = _current_room(actor, dm)
    state = dm.item_state(item.id)

    if action == Action.TAKE:
        if source == "inventory":
            return False, f"You are already carrying the {name}."
        if room is None:
            return False, "You cannot take anything while you are lost."
        room.includes.remove(item)
        actor.inventory.add(item)
        return True, (
            f"You pick up the {name} and store it in your inventory "
            f"(total carried weight: {actor.inventory.weight:.1f} kg)."
        )

    if action == Action.DROP:
        if source != "inventory":
            return False, (
                f"The {name} is not in your inventory, "
                "so there is nothing to drop."
            )
        if room is None:
            return False, "You cannot drop anything while you are lost."
        actor.inventory.remove(item)
        drop_cell = dm.actor_cell(actor) if dm.grid_movement else None
        room.includes.append(item.model_copy(update={"location": drop_cell}))
        return True, f"You set the {name} down here in {room.name}."

    if action == Action.INSPECT:
        return True, (
            f"You take a closer look at the {name}.\n"
            f"{item.desc}\n{_state_summary(state)}"
        )

    if action == Action.READ:
        return True, f"You read the {name}.\n{item.desc}"

    if action == Action.TURN_ON:
        if not state.functional:
            return False, f"The {name} is broken and will not power on."
        if state.powered_on:
            return False, f"The {name} is already powered on."
        state.powered_on = True
        return True, f"You switch the {name} on and it hums to life."

    if action == Action.TURN_OFF:
        if not state.powered_on:
            return False, f"The {name} is already switched off."
        state.powered_on = False
        return True, f"You switch the {name} off."

    if action == Action.OPEN:
        if state.open:
            return False, f"The {name} is already open."
        if state.locked:
            return False, (
                f"The {name} is locked. Unlock it before you can open it."
            )
        state.open = True
        return True, _reveal_hidden(dm, item, f"You open the {name}.")

    if action == Action.CLOSE:
        if not state.open:
            return False, f"The {name} is already closed."
        state.open = False
        return True, f"You close the {name}."

    if action == Action.UNLOCK:
        if not state.locked:
            return False, f"The {name} is not locked."
        state.locked = False
        return True, _reveal_hidden(dm, item, f"You unlock the {name}.")

    if action == Action.USE:
        if state.used:
            return False, f"You have already used the {name}."
        state.used = True
        return True, f"You use the {name}: {item.desc}"

    if action == Action.FIX:
        if state.functional:
            return False, f"The {name} appears to be in working order already."
        state.functional = True
        return True, f"You repair the {name}. It is functional again."

    if action == Action.SABOTAGE:
        if not state.functional:
            return False, f"The {name} is already broken."
        state.functional = False
        return True, f"You sabotage the {name}. It stops working."

    return False, f"{action.name} is not supported for the {name}."


## Perception Tools
@TM.register(observable=False)
def examine_surroundings(actor: Actor, dm: DungeonMaster) -> str:
    """Look around your current location and learn what is around you.

    Use this to survey the room you are in: your own cell, the items it holds
    with their bottom-left-relative cells, any other crew members present and
    the neighbouring rooms you could walk to.
    """
    room = _current_room(actor, dm)
    if room is None:
        return "You are lost and cannot make out where you are."
    return "\n".join([dm.room_enter(actor), dm.desc_surroundings(actor)])


## Inventory
@TM.register()
def interact_with(
    item_id: str, action_type: Action, actor: Actor, dm: DungeonMaster
) -> str:
    """Act on an item that is physically near you or that you are carrying.

    The item must be lying in your current room or already in your inventory.
    In grid mode, a room item is only reachable from its own cell or an
    immediately neighbouring cell (orthogonal or diagonal); the actor's and
    item's bottom-left-relative coordinates are reported when you are too far.
    An item only supports the actions it declares; asking it to do anything
    else is refused and the reply lists what it can do. Some actions also have
    requirements that must already hold - if they do not, the reply explains
    what is still missing and nothing changes. Whenever an action succeeds it
    may reveal extra details about the item.
    Items you carry stay with you when you move between rooms.

    Args:
        item_id: Unique id of the target item, e.g. "item_wrench".
        action_type: What to do with the item. One of "TAKE", "DROP",
            "INSPECT", "READ", "TURN_ON", "TURN_OFF", "OPEN", "CLOSE",
            "UNLOCK", "USE", "FIX" or "SABOTAGE".
    """
    item, source = _find_item(item_id, actor, dm)
    if item is None:
        return (
            f"You cannot find '{item_id}' here or on yourself. Only items "
            "in the current room or in your inventory can be interacted with."
        )

    if source == "room":
        unreachable = _item_out_of_reach(item, actor, dm)
        if unreachable:
            return unreachable

    action = _coerce_action(action_type)
    if action is None:
        choices = ", ".join(member.name for member in Action)
        return (
            f"'{action_type}' is not a supported action here. "
            f"Choose one of: {choices}."
        )

    if action in (Action.HIDE, Action.PLAY):
        tool = "hide" if action == Action.HIDE else "play_instrument"
        return (
            f"To {action.name.lower()} something, use the `{tool}` tool "
            "instead."
        )

    matching = item.matching_actions(action)
    if not matching:
        return _action_unavailable(item, action)

    allowed = item.satisfied_actions(action, dm)
    if not allowed:
        return _action_blocked(item, action, matching, dm)

    succeeded, result = _perform_action(item, action, actor, dm, source)
    if not succeeded:
        return result

    extra = [info.additional for info in allowed if info.additional]
    if extra:
        result = "\n".join([result, *extra])

    # Finally add the total time spent doing this action to actor
    duration = 0
    for a in item.actions:
        if a.action == action:
            duration = a.duration
            break

    logger.trace(
        f"Actor {actor} spends {duration} rounds on action {action.name}."
    )
    actor.acting_time_left += duration

    return result


@TM.register(observable=False)
def see_inventory(actor: Actor, dm: DungeonMaster) -> str:
    """List everything you are currently carrying.

    Use this to recall what you have on you before taking, dropping, using or
    giving something to another crew member.
    """
    items = list(actor.inventory.items.values())
    if not items:
        return "You are not carrying anything right now."

    lines = ["You are carrying:"]
    for item in items:
        lines.append(f"- {item.id}: {item.desc}")
    return "\n".join(lines)


@TM.register()
def give_item(
    item_id: str,
    character_id: str,
    actor: Actor,
    dm: DungeonMaster,
) -> str:
    """Hand an item you are carrying to another crew member.

    The other crew member must be standing in the same room as you. Use this
    to share tools and supplies with your companion.

    Args:
        item_id: Unique id of the item to hand over, e.g. "item_wrench".
        character_id: Name of the crew member to give it to, e.g. "maya" or
            "elias".
    """
    recipient = dm.resolve_actor(character_id)
    if recipient is None:
        known = ", ".join(sorted(dm.actor_names()))
        return (
            f"There is no crew member named '{character_id}'. "
            f"Known crew members: {known}."
        )

    if recipient is actor:
        return "You cannot give an item to yourself."

    unreachable = _actor_out_of_reach(actor, recipient, dm)
    if unreachable:
        return unreachable

    item = actor.inventory.get(item_id)
    if item is None:
        return (
            f"You are not carrying '{item_id}'. Check your inventory to see "
            "what you have on you."
        )

    actor.inventory.remove(item)
    recipient.inventory.add(item)
    return f"You hand the {item.name} to {recipient.name}."


## Movement
@TM.register()
def move_to(
    x: int | None = None,
    y: int | None = None,
    room_id: str | None = None,
    actor: Actor = None,
    dm: DungeonMaster = None,
) -> str:
    """Move to a cell in your current room or a directly connected neighbour.

    Cell coordinates are measured from the destination room's bottom-left
    corner: x grows to the right and y grows upward. Items are reported in the
    same coordinates, so stand in an item's cell or an immediately
    neighbouring cell to interact with it. You can only enter another room
    through a door joining the two rooms. Each move spends up to your remaining
    movement budget for the turn; if the target is farther than that, you stop
    partway and the reply reports how many steps remain.

    To leave your room, name a neighbouring room and omit x and y: your
    destination is then the cell just past the door, on that room's side, and
    the walk is routed through the doorway.

    Args:
        x: Target cell column, counted from the destination room's left wall.
        y: Target cell row, counted from the destination room's bottom wall.
        room_id: Destination room id. Omit it (or pass your current room) to
            move inside your current room. Another id must name a directly
            connected neighbouring room; with x and y omitted, that room's door
            entry cell becomes the destination.
    """
    return dm.move_actor_to_cell(actor, x, y, room_id)


def move_to_room(room_id: str, actor: Actor, dm: DungeonMaster) -> str:
    """Walk to another room of the station.

    You can only move into a room directly connected to the one you are in.
    When you arrive you receive a fresh description of your new location.

    Args:
        room_id: Unique id of the destination room, e.g. "room_central_hub".
    """
    return dm.move_actor(actor, room_id)


def configure_movement_tools(grid_movement: bool) -> None:
    """Expose the movement tool that matches the selected mode as `move_to`."""
    TM.register(name="move_to")(move_to if grid_movement else move_to_room)


## Internal State
@TM.register()
def speak(dialogue: str, actor: Actor, dm: DungeonMaster) -> str:
    """Say something out loud so nearby crew members hear it.

    Use this to talk to whoever is present in the same room, ask for help or
    share what you have discovered.

    Args:
        dialogue: The exact words you say out loud.
    """
    dm.record_speech(actor, dialogue)
    return f'You say: "{dialogue}"'


@TM.register(observable=False)
def log_internal_state(
    thought_string: str, affinity_delta: int, actor: Actor, dm: DungeonMaster
) -> str:
    """Record a private inner thought and how your feelings just changed.

    The thought stays in your head; it is only observed by the narrator and is
    never heard by other crew members. Use it to reason about your situation or
    to track how your relationship with the other crew member evolves.

    Args:
        thought_string: What is going through your mind right now.
        affinity_delta: How your affinity toward the other crew member changed,
            an integer from -3 (much colder) to +3 (much warmer).
    """
    actor.affinity += affinity_delta
    dm.record_internal(actor, thought_string, affinity_delta)
    return "(internal note logged)"


## Tasks
@TM.register(observable=False)
def see_todos(actor: Actor, dm: DungeonMaster) -> str:
    """List the tasks assigned to you, their current status and more details to
    help you to accomplish the task.

    Use this to recall what you are expected to accomplish. Open tasks are the
    ones you should work toward; finished tasks are shown as done. Tasks are
    verified by the narrator rather than by you, so you never tick them off
    yourself - you only act on them.
    """
    return dm.describe_todos(actor)


## Social, stealth and performance tools
@TM.register()
def shout(dialogue: str, actor: Actor, dm: DungeonMaster) -> str:
    """Shout something loud enough to carry into neighbouring rooms.

    Everyone in your room hears you clearly. Crew members in directly
    connected rooms may hear you too, but how much they make out depends on
    how sharp their senses are: keen listeners catch your name and where you
    are, others only your voice, and the least perceptive just that someone
    shouted nearby. This is louder and broader than `speak`.

    Args:
        dialogue: The exact words you shout.
    """
    return dm.shout(actor, dialogue)


@TM.register(observable=False)
def peek(room_id: str, actor: Actor, dm: DungeonMaster) -> str:
    """Secretly watch an adjoining room without being noticed.

    You can only peek into a room directly connected to the one you are in.
    You see who is there and what each of them last did, but nobody sees you
    doing it.

    Args:
        room_id: Unique id of the adjoining room to watch, e.g.
            "room_central_hub".
    """
    return dm.peek(actor, room_id)


@TM.register()
def hide(item_id: str, actor: Actor, dm: DungeonMaster) -> str:
    """Hide inside or under a piece of furniture to avoid being seen.

    Only items that are made for hiding - lockers, bunks, bins and the like -
    can conceal you. While hidden you do not appear in the room to others, but
    you are free to act; doing anything else visible gives you away. Someone
    who opens or unlocks the place you are hiding in will find you.

    Args:
        item_id: Unique id of the hiding place in your current room, e.g.
            "item_personal_footlocker".
    """
    item, source = _find_item(item_id, actor, dm)
    if item is None:
        return (
            f"You cannot find '{item_id}' here or on yourself. You can only "
            "hide in something in your current room."
        )
    if source != "room":
        return f"You cannot hide inside the {item.name}; it is in your hands."

    unreachable = _item_out_of_reach(item, actor, dm)
    if unreachable:
        return unreachable

    matching = item.matching_actions(Action.HIDE)
    if not matching:
        return _action_unavailable(item, Action.HIDE)

    allowed = item.satisfied_actions(Action.HIDE, dm)
    if not allowed:
        return _action_blocked(item, Action.HIDE, matching, dm)

    return dm.hide(actor, item)


@TM.register(observable=False)
def pickpocket(character_id: str, actor: Actor, dm: DungeonMaster) -> str:
    """Try to read another crew member's pockets to see what they carry.

    The other crew member must be in the same room. Success depends on your
    dexterity and a little luck. If you succeed you learn what they are
    carrying; use `steal` to actually take something. A failed attempt simply
    tells you nothing.

    Args:
        character_id: Name of the crew member to size up, e.g. "maya" or
            "elias".
    """
    target = dm.resolve_actor(character_id)
    if target is None:
        known = ", ".join(sorted(dm.actor_names()))
        return (
            f"There is no crew member named '{character_id}'. "
            f"Known crew members: {known}."
        )
    if target is actor:
        return "You cannot pick your own pockets."
    unreachable = _actor_out_of_reach(actor, target, dm)
    if unreachable:
        return unreachable
    if dm.is_hidden(target):
        return f"You cannot reach {target.name}'s pockets from here."

    succeeded, detail = dm.attr_check(actor, "dexterity", 12)
    if not succeeded:
        return (
            f"Your hand hovers near {target.name} but you cannot get a "
            f"clean read on their pockets. ({detail})"
        )

    items = list(target.inventory.items.values())
    if not items:
        return (
            f"You read {target.name}'s pockets and find nothing worth "
            f"taking. ({detail})"
        )
    lines = [f"You quietly read {target.name}'s pockets and find: ({detail})"]
    lines += [f"- {it.id}: {it.desc}" for it in items]
    return "\n".join(lines)


@TM.register(observable=False)
def steal(
    item_id: str, character_id: str, actor: Actor, dm: DungeonMaster
) -> str:
    """Take an item from another crew member's pockets unseen.

    First use `pickpocket` to see what they carry. Heavier items are harder to
    lift: the attempt is a dexterity check whose difficulty grows with the
    item's weight, plus a little luck. If it fails, the owner notices.

    Args:
        item_id: Unique id of the item to steal, e.g. "item_wrench".
        character_id: Name of the crew member to steal from, e.g. "maya" or
            "elias".
    """
    target = dm.resolve_actor(character_id)
    if target is None:
        known = ", ".join(sorted(dm.actor_names()))
        return (
            f"There is no crew member named '{character_id}'. "
            f"Known crew members: {known}."
        )
    if target is actor:
        return "You cannot steal from yourself."
    unreachable = _actor_out_of_reach(actor, target, dm)
    if unreachable:
        return unreachable
    if dm.is_hidden(target):
        return f"You cannot reach {target.name}'s pockets from here."

    item = target.inventory.get(item_id)
    if item is None:
        return (
            f"{target.name} is not carrying '{item_id}'. Use `pickpocket` "
            "to see what they have."
        )

    dc = 10 + max(1, math.ceil(item.weight))
    succeeded, detail = dm.attr_check(actor, "dexterity", dc)
    if not succeeded:
        dm.notice(
            target,
            f"You feel {actor.name}'s hand slip away from your pocket.",
        )
        return (
            f"Your fingers close on the {item.name} but it slips - "
            f"{target.name} notices. ({detail})"
        )

    target.inventory.remove(item)
    actor.inventory.add(item)
    return (
        f"You deftly lift the {item.name} from {target.name}'s pocket. "
        f"({detail})"
    )


@TM.register()
def play_instrument(item_id: str, actor: Actor, dm: DungeonMaster) -> str:
    """Play a musical instrument that is near you.

    Only items that are meant to be played can be used. How well it goes is a
    dexterity check decided by the narrator plus a little luck; a good
    performance may reveal something about the instrument.

    Args:
        item_id: Unique id of the instrument, e.g. "item_acoustic_guitar".
    """
    item, source = _find_item(item_id, actor, dm)
    if item is None:
        return f"You cannot find '{item_id}' here or on yourself."

    if source == "room":
        unreachable = _item_out_of_reach(item, actor, dm)
        if unreachable:
            return unreachable

    matching = item.matching_actions(Action.PLAY)
    if not matching:
        return _action_unavailable(item, Action.PLAY)

    allowed = item.satisfied_actions(Action.PLAY, dm)
    if not allowed:
        return _action_blocked(item, Action.PLAY, matching, dm)

    succeeded, detail = dm.attr_check(actor, "dexterity", 10)
    if not succeeded:
        return (
            f"You gamely play the {item.name}, but the notes come out "
            f"sour. ({detail})"
        )

    result = (
        f"You play the {item.name} skilfully and the melody rings out. "
        f"({detail})"
    )
    extra = [info.additional for info in allowed if info.additional]
    if extra:
        result = "\n".join([result, *extra])
    return result


@TM.register()
def sing(actor: Actor, dm: DungeonMaster) -> str:
    """Sing out loud for anyone nearby to hear.

    Whether the song lands is a charisma check decided by the narrator plus a
    little luck.
    """
    succeeded, detail = dm.attr_check(actor, "charisma", 10)
    if not succeeded:
        return f"You sing, but your voice cracks on the high notes. ({detail})"
    return (
        f"You sing a clear, steady song that carries around the room. "
        f"({detail})"
    )


@TM.register()
def wait(rounds: int, actor: Actor, dm: DungeonMaster) -> str:
    """Hold still and wait, letting the moment pass without acting.

    Use this to bide your time, watch, or give someone else the chance to
    make the first move.
    """
    actor.acting_time_left += rounds
    return "You wait and watch, letting the moment pass..."


@TM.register()
def sleep(actor: Actor, dm: DungeonMaster) -> str:
    """You can directly go to your bed to sleep, and start a new day."""
    actor.acting_time_left += 10  # NOTE(burak): sleep time is constant for now?
    return "You go to bed, fall asleep immediately after you lay down..."
