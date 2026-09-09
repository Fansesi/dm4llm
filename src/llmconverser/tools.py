import json

from loguru import logger

from llmconverser.actor import Actor
from llmconverser.dm import DungeonMaster
from llmconverser.structures import Action
from llmconverser.tools_manager import TM


@TM.register()
def get_weather(location: str, unit: str = "celsius") -> str:
    """Mock implementation of the target tool."""
    logger.debug(
        f"Executing get_weather for location='{location}' in unit='{unit}'"
    )
    # In a real environment, an external API call would occur here
    return json.dumps(
        {
            "location": location,
            "temperature": 25,
            "unit": unit,
            "condition": "Sunny",
        }
    )


## Perception Tools
@TM.register()
def examine_surroundings(actor: Actor, dm: DungeonMaster):
    return dm.explain_room(dm.map.get_room(actor.location))


## Inventory
@TM.register()
def interact_with(
    item_id: str, action_type: Action, actor: Actor, dm: DungeonMaster
):
    raise NotImplementedError


@TM.register()
def see_inventory(actor: Actor, dm: DungeonMaster):
    explanation = "Your inventory consists of the following:\n"

    for item in actor.inventory.items.values():
        explanation += f"-{item.id} - {item.desc}\n"

    return explanation


@TM.register()
def give_item(
    item_id: str,
    character_id: str,
    actor: Actor,
    dm: DungeonMaster,
):
    raise NotImplementedError


## Movement
@TM.register()
def move_to(room_id: str, actor: Actor, dm: DungeonMaster):
    raise NotImplementedError


# @TM.register()
# def wait(turns: int, actor: Actor, dm: DungeonMaster):
#     raise NotImplementedError


## Internal State
@TM.register()
def speak(dialogue: str, actor: Actor, dm: DungeonMaster):
    raise NotImplementedError


@TM.register()
def log_internal_state(
    thought_string: str, affinity_delta: int, actor: Actor, dm: DungeonMaster
):
    raise NotImplementedError
