"""Standalone assertions for co-located actor action visibility.

Runs without any test framework or network access:

    uv run python test/test_interactions.py
"""

import json
import os
import sys

sys.path.insert(
    0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src")
)

from llmconverser.actor import Actor
from llmconverser.dm import _format_action, initialize_dungeon_master
from llmconverser.tools import TM


def make_world():
    """A fresh world with Maya and Elias both starting in the Heat Engine Room."""
    dm = initialize_dungeon_master()
    maya = Actor(client=None, name="Maya")
    elias = Actor(client=None, name="Elias")
    dm.register_actor(maya)
    dm.register_actor(elias)
    return dm, maya, elias


class _FakeFunction:
    def __init__(self, name, arguments):
        self.name = name
        self.arguments = arguments


class _FakeToolCall:
    """Minimal stand-in for an OpenAI tool_call with a JSON argument string."""

    def __init__(self, name, arguments, id="call_1"):
        self.id = id
        self.type = "function"
        self.function = _FakeFunction(name, json.dumps(arguments))


def test_format_action():
    assert _format_action("speak", {}) == "speak()"
    rendered = _format_action(
        "interact_with", {"item_id": "item_wrench", "action_type": "TAKE"}
    )
    assert (
        rendered == "interact_with(item_id='item_wrench', action_type='TAKE')"
    )


def test_record_and_lookup():
    dm, maya, elias = make_world()

    assert dm.last_action_of("maya") is None
    assert dm.last_action_of(maya) is None

    dm.record_action(maya, "interact_with", {"item_id": "item_wrench"})
    assert dm.last_action_of(maya) == (
        "interact_with",
        {"item_id": "item_wrench"},
    )
    assert dm.last_action_of("MAYA") == dm.last_action_of(maya)

    # Arguments are copied, so later mutation of the caller's dict cannot leak.
    arguments = {"room_id": "room_central_hub"}
    dm.record_action(elias, "move_to", arguments)
    arguments["room_id"] = "somewhere_else"
    assert dm.last_action_of(elias) == (
        "move_to",
        {"room_id": "room_central_hub"},
    )


def test_room_enter_shows_generic_action():
    dm, maya, elias = make_world()
    dm.record_action(
        maya,
        "interact_with",
        {"item_id": "item_heat_engine", "action_type": "FIX"},
    )

    out = dm.room_enter(elias)
    assert (
        "Present with you: Maya (last action: "
        "interact_with(item_id='item_heat_engine', action_type='FIX'))."
    ) in out
    assert "Remember that you may respond" not in out


def test_room_enter_bare_name_before_acting():
    dm, maya, elias = make_world()
    out = dm.room_enter(elias)
    assert "Present with you: Maya." in out
    assert "last action:" not in out


def test_speak_renders_sentence_and_single_reminder():
    dm, maya, elias = make_world()
    dm.record_action(maya, "speak", {"dialogue": "Hand me the wrench."})

    out = dm.room_enter(elias)
    assert "Present with you: Maya." in out
    assert 'Maya says: "Hand me the wrench.".' in out
    assert (
        "(Remember that you may respond with `speak` tool, or just ignore and be on your way.)"
        in out
    )
    assert out.count("Remember that you may respond") == 1
    # A spoken action is not also rendered as a generic tool signature.
    assert "last action:" not in out


def test_speech_reminder_emitted_once_for_multiple_speakers():
    dm, maya, elias = make_world()
    third = Actor(client=None, name="Nadia")
    dm.register_actor(third)

    dm.record_action(maya, "speak", {"dialogue": "Hello."})
    dm.record_action(elias, "speak", {"dialogue": "Morning."})

    out = dm.room_enter(third)
    assert 'Maya says: "Hello.".' in out
    assert 'Elias says: "Morning.".' in out
    assert out.count("Remember that you may respond") == 1


def test_actions_not_shared_across_rooms():
    dm, maya, elias = make_world()
    dm.record_action(
        elias,
        "interact_with",
        {"item_id": "item_wrench", "action_type": "TAKE"},
    )
    dm.move_actor(elias, "room_electrical_workshop")

    out = dm.room_enter(maya)
    assert "You are alone in this room." in out
    assert "last action:" not in out
    assert "says:" not in out
    assert "Remember that you may respond" not in out


def test_observability_flags():
    for observable in ("speak", "interact_with", "give_item", "move_to"):
        assert TM.get_tool(observable).observable is True, observable
    for private in (
        "log_internal_state",
        "examine_surroundings",
        "see_inventory",
        "see_todos",
        "see_todo",
    ):
        assert TM.get_tool(private).observable is False, private


def test_execute_records_observable_only():
    dm, maya, elias = make_world()

    TM.execute_tool_calls(
        [_FakeToolCall("speak", {"dialogue": "Hello there."})], maya, dm
    )
    assert dm.last_action_of(maya) == ("speak", {"dialogue": "Hello there."})

    # A private tool must neither create nor overwrite a visible action.
    dm.record_action(elias, "speak", {"dialogue": "Hi."})
    before = dm.last_action_of(elias)
    TM.execute_tool_calls(
        [
            _FakeToolCall(
                "log_internal_state",
                {"thought_string": "secret worry", "affinity_delta": 1},
            )
        ],
        elias,
        dm,
    )
    assert dm.last_action_of(elias) == before


def main():
    tests = [
        test_format_action,
        test_record_and_lookup,
        test_room_enter_shows_generic_action,
        test_room_enter_bare_name_before_acting,
        test_speak_renders_sentence_and_single_reminder,
        test_speech_reminder_emitted_once_for_multiple_speakers,
        test_actions_not_shared_across_rooms,
        test_observability_flags,
        test_execute_records_observable_only,
    ]
    for test in tests:
        test()
        print(f"ok  {test.__name__}")
    print(f"\n{len(tests)} tests passed.")


if __name__ == "__main__":
    main()
