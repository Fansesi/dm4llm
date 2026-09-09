"""Standalone assertions for the completed LLMconverser tools.

Runs without any test framework or network access:

    uv run python test/test_tools.py
"""

import os
import sys

sys.path.insert(
    0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src")
)

from llmconverser.actor import Actor
from llmconverser.dm import initialize_dungeon_master
from llmconverser.structures import Action
from llmconverser.tools import (
    examine_surroundings,
    give_item,
    interact_with,
    log_internal_state,
    move_to,
    see_inventory,
    speak,
)
from llmconverser.tools_manager import TM


def make_world():
    """A fresh world with Maya and Elias both starting in the Heat Engine Room."""
    dm = initialize_dungeon_master()
    maya = Actor(client=None, name="Maya")
    elias = Actor(client=None, name="Elias")
    dm.register_actor(maya)
    dm.register_actor(elias)
    return dm, maya, elias


def test_schema_docs_and_enum():
    interact = TM.get_tool("interact_with")
    assert interact is not None
    params = interact.parameters_schema
    props = params["properties"]

    # actor/dm must never be advertised to the LLM
    assert "actor" not in props
    assert "dm" not in props

    assert "item_id" in props
    assert "item_id" in params["required"]
    assert props["item_id"]["description"]

    action = props["action_type"]
    assert action["type"] == "string"
    assert "TAKE" in action["enum"]
    assert "SABOTAGE" in action["enum"]
    assert "description" in action

    # every registered tool must hide actor/dm and carry a description
    for tool in TM.get_schemas():
        assert tool["function"]["description"].strip()
        assert "actor" not in tool["function"]["parameters"]["properties"]
        assert "dm" not in tool["function"]["parameters"]["properties"]


def test_inventory_and_surroundings_text():
    dm, maya, elias = make_world()

    out = see_inventory(maya, dm)
    assert "not carrying anything" in out

    interact_with("item_wrench", Action.TAKE, maya, dm)
    out = see_inventory(maya, dm)
    assert "item_wrench" in out

    out = examine_surroundings(maya, dm)
    assert "Heat Engine Room" in out
    assert "Elias" in out  # Elias is present in the same starting room


def test_move_to_adjacent_and_reachability():
    dm, maya, elias = make_world()
    assert maya.location == (0, 0)

    # Central Hub (1, 1) is not orthogonally adjacent to (0, 0)
    out = move_to("room_central_hub", maya, dm)
    assert "not directly connected" in out

    # Electrical Workshop (0, 1) is adjacent -> success
    out = move_to("room_electrical_workshop", maya, dm)
    assert "electrical" in out.lower()
    assert maya.location == (0, 1)

    out = move_to("room_bogus", maya, dm)
    assert "no room" in out

    # people-list bookkeeping updated correctly
    heat = dm.map.get_room(0, 0)
    workshop = dm.map.get_room(0, 1)
    assert maya not in heat.people
    assert maya in workshop.people
    assert elias in heat.people


def test_interact_and_give():
    dm, maya, elias = make_world()
    heat = dm.map.get_room(0, 0)

    out = interact_with("item_wrench", Action.TAKE, maya, dm)
    assert "pick up" in out
    assert maya.inventory.get("item_wrench") is not None
    assert all(i.id != "item_wrench" for i in heat.includes)

    out = interact_with("item_wrench", Action.INSPECT, maya, dm)
    assert "adjustable" in out

    out = interact_with("item_wrench", Action.USE, maya, dm)
    assert "use" in out.lower()
    out = interact_with("item_wrench", Action.USE, maya, dm)
    assert "already used" in out

    out = give_item("item_wrench", "elias", maya, dm)
    assert "Elias" in out
    assert maya.inventory.get("item_wrench") is None
    assert elias.inventory.get("item_wrench") is not None

    out = give_item("item_wrench", "zelda", maya, dm)
    assert "no crew member named 'zelda'" in out


def test_state_actions_and_room_rule():
    dm, maya, elias = make_world()

    interact_with("item_engine_oil", Action.TAKE, maya, dm)
    interact_with("item_engine_oil", Action.SABOTAGE, maya, dm)
    assert dm.item_state("item_engine_oil").functional is False

    out = interact_with("item_engine_oil", Action.TURN_ON, maya, dm)
    assert "broken" in out

    interact_with("item_engine_oil", Action.FIX, maya, dm)
    assert dm.item_state("item_engine_oil").functional is True

    # move Maya away from Elias; handing over must now fail
    move_to("room_meteorology_lab", maya, dm)  # (0, 0) -> (1, 0)
    out = give_item("item_engine_oil", "elias", maya, dm)
    assert "not in the same room" in out
    assert maya.inventory.get("item_engine_oil") is not None

    # back home, Maya can put the item down
    move_to("room_heat_engine", maya, dm)  # (1, 0) -> (0, 0)
    out = interact_with("item_engine_oil", Action.DROP, maya, dm)
    assert maya.inventory.get("item_engine_oil") is None
    assert any(
        i.id == "item_engine_oil" for i in dm.map.get_room(0, 0).includes
    )


def test_coercion_and_execute_func():
    dm, maya, elias = make_world()

    # lowercase string action coerced onto the Action enum by the manager
    out = TM.execute_func(
        "interact_with",
        {
            "item_id": "item_grease_rag",
            "action_type": "take",
            "actor": maya,
            "dm": dm,
        },
    )
    assert "pick up" in out
    assert maya.inventory.get("item_grease_rag") is not None

    # unrecognised action produces a helpful message instead of raising
    out = TM.execute_func(
        "interact_with",
        {
            "item_id": "item_grease_rag",
            "action_type": "DANCE",
            "actor": maya,
            "dm": dm,
        },
    )
    assert "not a supported action" in out


def test_speak_and_log_internal_state():
    dm, maya, elias = make_world()

    out = speak("Hello, is anyone there?", maya, dm)
    assert "Hello, is anyone there?" in out
    assert dm.transcript[-1]["speaker"] == "Maya"
    assert dm.transcript[-1]["dialogue"] == "Hello, is anyone there?"

    log_internal_state("I trust Elias a little more now.", 2, maya, dm)
    assert maya.affinity == 2
    assert dm.internal_log[-1]["affinity"] == 2

    log_internal_state("That rubbed me the wrong way.", -1, maya, dm)
    assert maya.affinity == 1


if __name__ == "__main__":
    tests = [
        (name, fn)
        for name, fn in sorted(globals().items())
        if name.startswith("test_") and callable(fn)
    ]
    for name, fn in tests:
        fn()
        print(f"ok: {name}")
    print(f"\nAll {len(tests)} tests passed.")
