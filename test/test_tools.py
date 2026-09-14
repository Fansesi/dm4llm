"""Standalone assertions for the completed LLMconverser tools.

Runs without any test framework or network access:

    uv run python test/test_tools.py
"""

import json
import os
import sys

sys.path.insert(
    0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src")
)

from llmconverser.actor import Actor
from llmconverser.dm import initialize_dungeon_master
from llmconverser.models.objectives import Condition, ItemStateCheck
from llmconverser.models.primitives import Skills
from llmconverser.tools import (
    TM,
    examine_surroundings,
    give_item,
    hide,
    interact_with,
    log_internal_state,
    move_to,
    peek,
    pickpocket,
    play_instrument,
    see_inventory,
    shout,
    sing,
    speak,
    steal,
    wait,
)
from llmconverser.models.world import Action, ActionInfo


def allow_all_items(dm):
    """Give every item a baseline ActionInfo for each Action.

    Items only support the actions they explicitly declare, so tests that are
    not about gating must grant the actions they exercise.
    """
    baseline = [ActionInfo(action=member, additional="") for member in Action]
    for room in dm.map.rooms.values():
        for index, item in enumerate(room.includes):
            room.includes[index] = item.model_copy(
                update={"actions": list(baseline)}
            )


def set_item_actions(dm, item_id, *infos):
    """Replace the declared ActionInfo entries of one room item."""
    for room in dm.map.rooms.values():
        for index, item in enumerate(room.includes):
            if item.id == item_id:
                room.includes[index] = item.model_copy(
                    update={"actions": list(infos)}
                )
                return
    raise AssertionError(f"{item_id} is not in any room")


def make_world():
    """A fresh world with Maya and Elias both starting in the Heat Engine Room."""
    dm = initialize_dungeon_master()
    maya = Actor(client=None, name="Maya")
    elias = Actor(client=None, name="Elias")
    dm.register_actor(maya)
    dm.register_actor(elias)
    allow_all_items(dm)
    return dm, maya, elias


class FixedRng:
    """Deterministic stand-in for dm.rng (always rolls the same d20)."""

    def __init__(self, value):
        self.value = value

    def randint(self, a, b):
        return max(a, min(b, self.value))


class _FakeFunction:
    def __init__(self, name, arguments):
        self.name = name
        self.arguments = json.dumps(arguments)


class _FakeToolCall:
    def __init__(self, name, arguments, id="call_1"):
        self.id = id
        self.function = _FakeFunction(name, arguments)


def _room_item(dm, room_id, item_id):
    room = dm.map.get_room(*dm.map.coord_of(room_id))
    return next(item for item in room.includes if item.id == item_id)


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

    # occupancy is derived from Actor.location
    assert maya not in dm.actors_in("room_heat_engine")
    assert maya in dm.actors_in("room_electrical_workshop")
    assert elias in dm.actors_in("room_heat_engine")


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


def test_item_without_actions_refuses_everything():
    dm, maya, elias = make_world()
    set_item_actions(dm, "item_wrench")  # no ActionInfo declared

    out = interact_with("item_wrench", Action.TAKE, maya, dm)
    assert "offers no actions" in out
    assert maya.inventory.get("item_wrench") is None


def test_undeclared_action_lists_available_actions():
    dm, maya, elias = make_world()
    set_item_actions(
        dm, "item_metal_toolbox", ActionInfo(action=Action.OPEN, additional="")
    )

    out = interact_with("item_metal_toolbox", Action.TAKE, maya, dm)
    assert "cannot TAKE" in out
    assert "OPEN" in out
    assert maya.inventory.get("item_metal_toolbox") is None


def test_declared_action_blocked_until_condition_holds():
    dm, maya, elias = make_world()
    set_item_actions(
        dm,
        "item_metal_toolbox",
        ActionInfo(
            action=Action.OPEN,
            condition=Condition(
                item_state=ItemStateCheck(
                    item_id="item_metal_toolbox", locked=False
                )
            ),
            additional="Inside you find a spare pressure valve.",
        ),
    )

    dm.item_state("item_metal_toolbox").locked = True
    out = interact_with("item_metal_toolbox", Action.OPEN, maya, dm)
    assert "cannot OPEN" in out
    assert "locked" in out.lower()
    assert dm.item_state("item_metal_toolbox").open is False

    dm.item_state("item_metal_toolbox").locked = False
    out = interact_with("item_metal_toolbox", Action.OPEN, maya, dm)
    assert dm.item_state("item_metal_toolbox").open is True
    assert "spare pressure valve" in out


def test_blocked_action_prefers_explicit_failure_message():
    dm, maya, elias = make_world()
    set_item_actions(
        dm,
        "item_metal_toolbox",
        ActionInfo(
            action=Action.OPEN,
            condition=Condition(
                item_state=ItemStateCheck(
                    item_id="item_metal_toolbox", locked=False
                )
            ),
            additional="Inside: a spare valve.",
            failure_message="The toolbox is padlocked shut.",
        ),
    )
    dm.item_state("item_metal_toolbox").locked = True

    out = interact_with("item_metal_toolbox", Action.OPEN, maya, dm)
    assert out == "The toolbox is padlocked shut."


def test_additional_revealed_only_on_success():
    dm, maya, elias = make_world()
    set_item_actions(
        dm,
        "item_wrench",
        ActionInfo(action=Action.TAKE, additional="The grip is worn smooth."),
        ActionInfo(
            action=Action.INSPECT,
            additional="A hidden compartment holds a spare pin.",
        ),
    )

    out = interact_with("item_wrench", Action.TAKE, maya, dm)
    assert "grip is worn smooth" in out

    # a base-state refusal must not leak the additional information
    out = interact_with("item_wrench", Action.TAKE, maya, dm)
    assert "already carrying" in out
    assert "grip is worn smooth" not in out

    out = interact_with("item_wrench", Action.INSPECT, maya, dm)
    assert "hidden compartment" in out


def test_item_action_helpers_are_strict():
    dm, maya, elias = make_world()

    def toolbox():
        return next(
            item
            for item in dm.map.get_room(0, 0).includes
            if item.id == "item_metal_toolbox"
        )

    # baseline from allow_all_items declares every action without conditions
    assert toolbox().matching_actions(Action.OPEN)
    assert toolbox().satisfied_actions(Action.OPEN, dm)

    set_item_actions(
        dm,
        "item_metal_toolbox",
        ActionInfo(
            action=Action.OPEN,
            condition=Condition(
                item_state=ItemStateCheck(
                    item_id="item_metal_toolbox", locked=False
                )
            ),
        ),
    )
    assert toolbox().matching_actions(Action.OPEN)
    assert toolbox().matching_actions(Action.TAKE) == []

    dm.item_state("item_metal_toolbox").locked = True
    assert toolbox().satisfied_actions(Action.OPEN, dm) == []


## Social, stealth and performance tools


def test_tools_registered_and_flags():
    expected = {
        "shout": True,
        "peek": False,
        "hide": True,
        "pickpocket": False,
        "steal": False,
        "play_instrument": True,
        "sing": True,
        "wait": True,
    }
    for name, observable in expected.items():
        tool = TM.get_tool(name)
        assert tool is not None, name
        assert tool.observable is observable, name
        params = tool.parameters_schema["properties"]
        assert "actor" not in params and "dm" not in params, name

    assert "dialogue" in TM.get_tool("shout").parameters_schema["properties"]
    assert "room_id" in TM.get_tool("peek").parameters_schema["properties"]
    hide_params = TM.get_tool("hide").parameters_schema
    assert "item_id" in hide_params["properties"]
    assert "item_id" in hide_params["required"]
    pick_params = TM.get_tool("pickpocket").parameters_schema
    assert "character_id" in pick_params["properties"]


def test_wait_sing_and_play_rolls():
    dm, maya, _ = make_world()
    dm.rng = FixedRng(20)
    assert "wait" in wait(maya, dm).lower()

    assert "charisma" in sing(maya, dm) and "DC 10" in sing(maya, dm)
    maya.skills.charisma = 5
    dm.rng = FixedRng(1)
    assert "cracks" in sing(maya, dm).lower()

    coord = dm.map.coord_of("room_recreation_lounge")
    maya.location = coord
    guitar = _room_item(dm, "room_recreation_lounge", "item_acoustic_guitar")
    assert guitar.matching_actions(Action.PLAY)

    maya.skills.dexterity = 15
    dm.rng = FixedRng(20)
    out = play_instrument("item_acoustic_guitar", maya, dm)
    assert "skilfully" in out

    maya.skills.dexterity = 5
    dm.rng = FixedRng(1)
    assert "sour" in play_instrument("item_acoustic_guitar", maya, dm).lower()

    # an item that does not declare PLAY is refused
    set_item_actions(dm, "item_dartboard", ActionInfo(action=Action.INSPECT))
    assert "cannot PLAY" in play_instrument("item_dartboard", maya, dm)


def test_hide_reveal_and_conditions():
    dm, maya, elias = make_world()
    set_item_actions(
        dm,
        "item_metal_toolbox",
        ActionInfo(action=Action.HIDE, additional="hidden"),
        ActionInfo(action=Action.OPEN, additional="opened"),
    )

    # a satisfied HIDE conceals the actor
    out = hide("item_metal_toolbox", maya, dm)
    assert "hidden" in out.lower()
    assert dm.is_hidden(maya)
    assert maya not in dm.actors_in("room_heat_engine")
    assert "hidden inside" in dm.room_enter(maya).lower()
    assert "Maya" not in dm.room_enter(elias)

    # opening the container reveals and releases her
    out = interact_with("item_metal_toolbox", Action.OPEN, elias, dm)
    assert "Maya" in out and "hiding inside" in out
    assert not dm.is_hidden(maya)
    assert maya in dm.actors_in("room_heat_engine")

    # a declared HIDE whose Condition fails is refused with its message
    set_item_actions(
        dm,
        "item_metal_toolbox",
        ActionInfo(
            action=Action.HIDE,
            condition=Condition(
                item_state=ItemStateCheck(
                    item_id="item_metal_toolbox", locked=True
                )
            ),
            failure_message="The toolbox is clamped shut.",
        ),
    )
    dm.item_state("item_metal_toolbox").locked = False
    assert (
        hide("item_metal_toolbox", maya, dm) == "The toolbox is clamped shut."
    )
    assert not dm.is_hidden(maya)

    # an item that never declares HIDE cannot conceal anyone
    set_item_actions(dm, "item_wrench", ActionInfo(action=Action.TAKE))
    assert "cannot HIDE" in hide("item_wrench", maya, dm)


def test_emergence_on_observable_action():
    dm, maya, _ = make_world()
    set_item_actions(dm, "item_metal_toolbox", ActionInfo(action=Action.HIDE))
    hide("item_metal_toolbox", maya, dm)
    assert dm.is_hidden(maya)

    # private tools leave her hidden
    TM.execute_tool_calls([_FakeToolCall("see_inventory", {})], maya, dm)
    assert dm.is_hidden(maya)

    # hide itself does not emerge her
    TM.execute_tool_calls(
        [_FakeToolCall("hide", {"item_id": "item_metal_toolbox"})], maya, dm
    )
    assert dm.is_hidden(maya)

    # any other observable action does
    TM.execute_tool_calls([_FakeToolCall("wait", {})], maya, dm)
    assert not dm.is_hidden(maya)


def test_shout_perception_buckets():
    dm, maya, _ = make_world()
    keen = Actor(client=None, name="Keen", skills=Skills(wisdom=16))
    mid = Actor(client=None, name="Mid", skills=Skills(wisdom=13))
    dull = Actor(client=None, name="Dull", skills=Skills(wisdom=8))
    far = Actor(client=None, name="Far", skills=Skills(wisdom=20))
    for actor in (keen, mid, dull):
        dm.register_actor(actor)
    dm.register_actor(far, location=(9, 9))

    out = shout("Fire in the galley!", maya, dm)
    assert out == 'You shout: "Fire in the galley!"'

    keen_line = dm.consume_notices("keen")[0]
    assert "Maya" in keen_line and "Heat Engine Room" in keen_line

    mid_line = dm.consume_notices("mid")[0]
    assert "Maya" in mid_line and "Heat Engine Room" not in mid_line

    dull_line = dm.consume_notices("dull")[0]
    assert "Someone shouts" in dull_line and "Maya" not in dull_line

    # the shouter and actors in distant rooms hear nothing
    assert dm.consume_notices("maya") == []
    assert dm.consume_notices("far") == []


def test_peek_adjacency_and_privacy():
    dm, maya, elias = make_world()
    Tool = TM.get_tool("peek")
    assert Tool.observable is False

    coord = dm.map.neighbors(*maya.location)[0]
    room_id = dm.map.get_room(*coord).id
    elias.location = coord
    dm.record_action(
        elias, "interact_with", {"item_id": "x", "action_type": "TAKE"}
    )

    out = peek(room_id, maya, dm)
    assert "Elias" in out and "interact_with" in out

    # a room that is not directly connected is refused
    far = next(
        c
        for c in dm.map.rooms
        if abs(c[0] - maya.location[0]) + abs(c[1] - maya.location[1]) > 1
    )
    far_id = dm.map.get_room(*far).id
    assert "directly connected" in peek(far_id, maya, dm)

    assert "no room with the id" in peek("room_nowhere", maya, dm)


def test_pickpocket_and_steal():
    dm, maya, elias = make_world()
    wrench = _room_item(dm, "room_heat_engine", "item_wrench")
    dm.map.get_room(*maya.location).includes.remove(wrench)
    elias.inventory.add(wrench)

    # a good roll reads the target's pockets
    maya.skills.dexterity = 10
    dm.rng = FixedRng(20)
    out = pickpocket("elias", maya, dm)
    assert "item_wrench" in out

    # a poor roll reveals nothing
    dm.rng = FixedRng(1)
    out = pickpocket("elias", maya, dm)
    assert "item_wrench" not in out

    # a hidden target cannot be reached
    dm.hidden["elias"] = "item_metal_toolbox"
    assert "cannot reach" in pickpocket("elias", maya, dm)
    dm.emerge(elias)

    # a successful steal transfers the item
    dm.rng = FixedRng(20)
    out = steal("item_wrench", "elias", maya, dm)
    assert "lift" in out
    assert maya.inventory.get("item_wrench") is not None
    assert elias.inventory.get("item_wrench") is None

    # put it back, then fail: the owner is notified and keeps the item
    maya.inventory.remove(wrench)
    elias.inventory.add(wrench)
    maya.skills.dexterity = 1
    dm.rng = FixedRng(1)
    out = steal("item_wrench", "elias", maya, dm)
    assert "notices" in out
    assert elias.inventory.get("item_wrench") is not None
    notices = dm.consume_notices("elias")
    assert notices and "hand" in notices[0]

    # same-room requirement and self-target are refused
    elias.location = dm.map.neighbors(*maya.location)[0]
    assert "same room" in pickpocket("elias", maya, dm)
    assert "yourself" in steal("item_wrench", "maya", maya, dm)


def test_interact_with_redirects_hide_and_play():
    dm, maya, _ = make_world()
    assert "`hide`" in interact_with("item_wrench", Action.HIDE, maya, dm)
    assert "`play_instrument`" in interact_with(
        "item_wrench", Action.PLAY, maya, dm
    )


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
