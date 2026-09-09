"""Standalone assertions for the DM-verified TODO system.

Runs without any test framework or network access:

    uv run python test/test_todos.py
"""

import os
import sys

sys.path.insert(
    0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src")
)

from llmconverser.actor import Actor
from llmconverser.conditions import evaluate
from llmconverser.dm import initialize_dungeon_master
from llmconverser.structures import Action, Todo, TodoStatus
from llmconverser.tools import (
    interact_with,
    log_internal_state,
    move_to,
    see_todo,
    see_todos,
)
from llmconverser.tools_manager import TM


def make_world():
    """A fresh world with Maya and Elias both in the Heat Engine Room."""
    dm = initialize_dungeon_master()
    maya = Actor(client=None, name="Maya")
    elias = Actor(client=None, name="Elias")
    dm.register_actor(maya)
    dm.register_actor(elias)
    return dm, maya, elias


def _fix_engine_todo():
    return Todo(
        id="fix-heat-engine",
        title="Fix the heat engine",
        description="Make the heat engine functional again.",
        assigned_to="maya",
        required=True,
        condition={
            "check": "item_state",
            "item_id": "item_heat_engine",
            "functional": True,
        },
    )


def test_todo_tools_registered_and_readonly():
    see = TM.get_tool("see_todos")
    detail = TM.get_tool("see_todo")
    assert see is not None and detail is not None

    for tool in (see, detail):
        params = tool.parameters_schema
        assert "actor" not in params["properties"]
        assert "dm" not in params["properties"]
        assert tool.description

    detail_params = detail.parameters_schema
    assert "todo_id" in detail_params["properties"]
    assert "todo_id" in detail_params["required"]

    # there must be no way for an actor to complete a task themselves
    for banned in (
        "complete_todo",
        "finish_todo",
        "tick_todo",
        "mark_todo_done",
        "resolve_todo",
    ):
        assert TM.get_tool(banned) is None


def test_assign_validation():
    dm, maya, elias = make_world()

    try:
        dm.assign_todo(
            Todo(
                id="x",
                title="x",
                assigned_to="zelda",
                condition=lambda d: True,
            )
        )
        raise AssertionError("assigning to an unknown actor should raise")
    except ValueError as error:
        assert "unknown actor" in str(error)

    dm.assign_todo(
        Todo(id="t1", title="t1", assigned_to="maya", condition=lambda d: True)
    )
    assert dm.get_todo("t1") is not None

    try:
        dm.assign_todo(
            Todo(
                id="t1",
                title="duplicate",
                assigned_to="maya",
                condition=lambda d: True,
            )
        )
        raise AssertionError("duplicate todo id should raise")
    except ValueError as error:
        assert "already assigned" in str(error)

    try:
        dm.assign_todo(
            Todo(
                id="t2",
                title="t2",
                assigned_to="maya",
                condition={"check": "bogus_check"},
            )
        )
        raise AssertionError("unknown check should raise")
    except ValueError as error:
        assert "Unknown condition check" in str(error)

    try:
        dm.assign_todo(
            Todo(
                id="t3",
                title="t3",
                assigned_to="maya",
                condition={
                    "check": "item_state",
                    "item_id": "item_heat_engine",
                    "speed": True,
                },
            )
        )
        raise AssertionError("unknown item_state field should raise")
    except ValueError as error:
        assert "item_state field" in str(error)


def test_condition_atoms_combinations_and_callable():
    dm, maya, elias = make_world()

    # Maya starts in the Heat Engine Room next to Elias and a wrench.
    assert (
        evaluate(
            {
                "check": "actor_at",
                "actor": "maya",
                "room_id": "room_heat_engine",
            },
            dm,
        )
        is True
    )
    assert (
        evaluate(
            {
                "check": "actor_at",
                "actor": "maya",
                "room_id": "room_biology_lab",
            },
            dm,
        )
        is False
    )
    assert (
        evaluate(
            {
                "check": "room_contains",
                "room_id": "room_airlock_staging",
                "item_id": "item_flare_gun",
            },
            dm,
        )
        is True
    )
    assert (
        evaluate({"check": "same_room", "actors": ["maya", "elias"]}, dm)
        is True
    )

    # raw callable escape hatch + inventory/affinity atoms (still in the room)
    assert (
        evaluate(lambda d: d.item_state("item_wrench").functional, dm) is True
    )

    interact_with("item_wrench", Action.TAKE, maya, dm)
    assert (
        evaluate(
            {"check": "carries", "actor": "maya", "item_id": "item_wrench"},
            dm,
        )
        is True
    )

    log_internal_state("warming up to the crew", 2, maya, dm)
    assert (
        evaluate({"check": "affinity_at_least", "actor": "maya", "min": 1}, dm)
        is True
    )

    # Moving apart makes same_room false and updates actor_at.
    move_to("room_electrical_workshop", maya, dm)
    assert (
        evaluate({"check": "same_room", "actors": ["elias", "maya"]}, dm)
        is False
    )
    assert (
        evaluate(
            {
                "check": "actor_at",
                "actor": "maya",
                "room_id": "room_electrical_workshop",
            },
            dm,
        )
        is True
    )

    base = {
        "all": [
            {
                "check": "actor_at",
                "actor": "elias",
                "room_id": "room_heat_engine",
            },
            {
                "check": "room_contains",
                "room_id": "room_airlock_staging",
                "item_id": "item_flare_gun",
            },
        ]
    }
    assert evaluate(base, dm) is True
    assert (
        evaluate(
            {
                "any": [
                    base,
                    {
                        "check": "actor_at",
                        "actor": "maya",
                        "room_id": "room_biology_lab",
                    },
                ]
            },
            dm,
        )
        is True
    )
    assert evaluate({"not": base}, dm) is False


def test_todo_lifecycle_and_dm_completion():
    dm, maya, elias = make_world()
    dm.item_state("item_heat_engine").functional = False

    dm.assign_todo(_fix_engine_todo())
    dm.assign_todo(
        Todo(
            id="recover-flare",
            title="Recover the flare gun",
            assigned_to="elias",
            required=False,
            condition={
                "check": "carries",
                "actor": "elias",
                "item_id": "item_flare_gun",
            },
        )
    )

    assert not dm.scenario_complete()
    assert dm.get_todo("fix-heat-engine").status == TodoStatus.OPEN

    # engine still broken -> nothing completes at the end of round 1
    assert dm.end_of_round() == []
    assert dm.round == 1
    assert dm.get_todo("fix-heat-engine").status == TodoStatus.OPEN

    # Maya actually fixes the engine through the normal world tool
    interact_with("item_heat_engine", Action.FIX, maya, dm)

    completed = dm.end_of_round()
    assert [t.id for t in completed] == ["fix-heat-engine"]

    fix = dm.get_todo("fix-heat-engine")
    assert fix.status == TodoStatus.DONE
    assert fix.completed_at_round == 2

    # optional task is still open but does not block scenario completion
    assert dm.get_todo("recover-flare").status == TodoStatus.OPEN
    assert dm.scenario_complete()

    # DM queued feedback for the actor, surfaced by the next prompt
    assert dm.pending_feedback("maya") == ["Completed: Fix the heat engine."]
    prompt = dm.compose_for_tool_call(maya)
    assert "Completed: Fix the heat engine" in prompt
    assert dm.pending_feedback("maya") == []

    # completion is monotonic: breaking it again does not reopen the task
    interact_with("item_heat_engine", Action.SABOTAGE, maya, dm)
    assert dm.end_of_round() == []
    assert dm.get_todo("fix-heat-engine").status == TodoStatus.DONE


def test_see_todos_and_see_todo_text():
    dm, maya, elias = make_world()
    dm.item_state("item_heat_engine").functional = False
    dm.assign_todo(_fix_engine_todo())

    listing = see_todos(maya, dm)
    assert "[open] fix-heat-engine: Fix the heat engine (required)" in listing

    detail = see_todo("fix-heat-engine", maya, dm)
    assert "Fix the heat engine" in detail
    assert "Make the heat engine functional again." in detail
    assert "Status: open" in detail

    # an actor cannot read another actor's task, and unknown ids are reported
    assert "not one of your tasks" in see_todo("fix-heat-engine", elias, dm)
    assert "no task with the id 'nope'" in see_todo("nope", maya, dm)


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
