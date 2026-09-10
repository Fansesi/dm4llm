"""Standalone assertions for the DM-verified TODO system.

Runs without any test framework or network access:

    uv run python test/test_todos.py
"""

import os
import sys

sys.path.insert(
    0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src")
)

from pydantic import ValidationError

from llmconverser.actor import Actor
from llmconverser.conditions import (
    ActorAtCheck,
    AffinityAtLeastCheck,
    CarriesCheck,
    Condition,
    ItemStateCheck,
    RoomContainsCheck,
    SameRoomCheck,
    SkillsAtLeastCheck,
    evaluate,
)
from llmconverser.dm import initialize_dungeon_master
from llmconverser.structures import Action
from llmconverser.todos import Todo, TodoStatus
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
        condition=Condition(
            item_state=ItemStateCheck(
                item_id="item_heat_engine", functional=True
            )
        ),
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


def test_condition_model_validation():
    # extra fields are rejected (typo protection)
    try:
        ItemStateCheck(item_id="item_heat_engine", speed=True)
        raise AssertionError("unknown item_state field should raise")
    except ValidationError:
        pass

    # an empty Condition is rejected
    try:
        Condition()
        raise AssertionError("empty Condition should raise")
    except ValidationError:
        pass

    # an item_state check with no expected field is rejected
    try:
        ItemStateCheck(item_id="item_heat_engine")
        raise AssertionError("empty item_state check should raise")
    except ValidationError:
        pass

    # a skill check with no thresholds is rejected
    try:
        SkillsAtLeastCheck(actor="maya")
        raise AssertionError("empty skills check should raise")
    except ValidationError:
        pass

    # the legacy {"check": ...} dict shape is no longer accepted
    try:
        Condition.model_validate(
            {"check": "item_state", "item_id": "item_heat_engine"}
        )
        raise AssertionError("legacy check dict should raise")
    except ValidationError:
        pass

    # the `not` alias works, and so does the not_ field name
    inner = Condition(
        actor_at=ActorAtCheck(actor="maya", room_id="room_heat_engine")
    )
    assert Condition.model_validate({"not": inner}) is not None
    assert Condition(not_=inner) is not None


def test_assign_validation():
    dm, maya, elias = make_world()

    try:
        dm.assign_todo(
            Todo(
                id="x",
                title="x",
                assigned_to="zelda",
                condition=Condition(custom=lambda d: True),
            )
        )
        raise AssertionError("assigning to an unknown actor should raise")
    except ValueError as error:
        assert "unknown actor" in str(error)

    dm.assign_todo(
        Todo(
            id="t1",
            title="t1",
            assigned_to="maya",
            condition=Condition(custom=lambda d: True),
        )
    )
    assert dm.get_todo("t1") is not None

    try:
        dm.assign_todo(
            Todo(
                id="t1",
                title="duplicate",
                assigned_to="maya",
                condition=Condition(custom=lambda d: True),
            )
        )
        raise AssertionError("duplicate todo id should raise")
    except ValueError as error:
        assert "already assigned" in str(error)


def test_condition_atoms_combinations_and_callable():
    dm, maya, elias = make_world()

    assert (
        evaluate(
            Condition(
                actor_at=ActorAtCheck(actor="maya", room_id="room_heat_engine")
            ),
            dm,
        )
        is True
    )
    assert (
        evaluate(
            Condition(
                actor_at=ActorAtCheck(actor="maya", room_id="room_biology_lab")
            ),
            dm,
        )
        is False
    )
    assert (
        evaluate(
            Condition(
                room_contains=RoomContainsCheck(
                    room_id="room_airlock_staging", item_id="item_flare_gun"
                )
            ),
            dm,
        )
        is True
    )
    assert (
        evaluate(
            Condition(same_room=SameRoomCheck(actors=["maya", "elias"])), dm
        )
        is True
    )

    # custom escape hatch
    assert (
        evaluate(
            Condition(custom=lambda d: d.item_state("item_wrench").functional),
            dm,
        )
        is True
    )

    interact_with("item_wrench", Action.TAKE, maya, dm)
    assert (
        evaluate(
            Condition(
                carries=CarriesCheck(actor="maya", item_id="item_wrench")
            ),
            dm,
        )
        is True
    )

    log_internal_state("warming up to the crew", 2, maya, dm)
    assert (
        evaluate(
            Condition(
                affinity_at_least=AffinityAtLeastCheck(actor="maya", minimum=1)
            ),
            dm,
        )
        is True
    )

    # implicit AND: one failing field makes the whole Condition false
    assert (
        evaluate(
            Condition(
                carries=CarriesCheck(actor="maya", item_id="item_wrench"),
                actor_at=ActorAtCheck(actor="maya", room_id="room_biology_lab"),
            ),
            dm,
        )
        is False
    )

    # Moving apart makes same_room false and updates actor_at.
    move_to("room_electrical_workshop", maya, dm)
    assert (
        evaluate(
            Condition(same_room=SameRoomCheck(actors=["elias", "maya"])), dm
        )
        is False
    )
    assert (
        evaluate(
            Condition(
                actor_at=ActorAtCheck(
                    actor="maya", room_id="room_electrical_workshop"
                )
            ),
            dm,
        )
        is True
    )

    base = Condition(
        all=[
            Condition(
                actor_at=ActorAtCheck(actor="elias", room_id="room_heat_engine")
            ),
            Condition(
                room_contains=RoomContainsCheck(
                    room_id="room_airlock_staging", item_id="item_flare_gun"
                )
            ),
        ]
    )
    assert evaluate(base, dm) is True
    assert (
        evaluate(
            Condition(
                any=[
                    base,
                    Condition(
                        actor_at=ActorAtCheck(
                            actor="maya", room_id="room_biology_lab"
                        )
                    ),
                ]
            ),
            dm,
        )
        is True
    )
    assert evaluate(Condition(not_=base), dm) is False


def test_skills_at_least_check_and_action_gating():
    dm, maya, elias = make_world()

    dexterous = Condition(
        skills_at_least=SkillsAtLeastCheck(actor="maya", dexterity=12)
    )

    # Maya starts at dexterity 10 -> unmet
    assert evaluate(dexterous, dm) is False

    maya.skills.dexterity = 12
    assert evaluate(dexterous, dm) is True

    # multiple thresholds combine as implicit AND
    both = Condition(
        skills_at_least=SkillsAtLeastCheck(
            actor="maya", dexterity=12, strength=14
        )
    )
    assert evaluate(both, dm) is False
    maya.skills.strength = 15
    assert evaluate(both, dm) is True

    # unknown actor is False, not an exception
    assert (
        evaluate(
            Condition(
                skills_at_least=SkillsAtLeastCheck(actor="ghost", dexterity=1)
            ),
            dm,
        )
        is False
    )

    # extra (typo) skill is rejected at construction
    try:
        SkillsAtLeastCheck(actor="maya", luck=5)
        raise AssertionError("unknown skill field should raise")
    except ValidationError:
        pass

    # action gating: a handler can use evaluate() as a precondition
    def pick_lock(actor, dungeon_master):
        requirement = Condition(
            all=[
                Condition(
                    skills_at_least=SkillsAtLeastCheck(
                        actor=actor.name, dexterity=12
                    )
                ),
                Condition(
                    carries=CarriesCheck(
                        actor=actor.name, item_id="item_wrench"
                    )
                ),
            ]
        )
        if not evaluate(requirement, dungeon_master):
            return "Your hands are not steady enough for this lock."
        return "The lock clicks open."

    # dexterous now, but no wrench yet -> refused
    assert "not steady" in pick_lock(maya, dm)
    interact_with("item_wrench", Action.TAKE, maya, dm)
    assert "clicks open" in pick_lock(maya, dm)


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
            condition=Condition(
                carries=CarriesCheck(actor="elias", item_id="item_flare_gun")
            ),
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
