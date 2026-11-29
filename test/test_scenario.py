"""Standalone assertions for scenario save/load and runtime reconstruction.

Runs without any test framework or network access:

    uv run python test/test_scenario.py
"""

import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(
    0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src")
)

from dm4llm.__main__ import setup_world
from dm4llm.actor import Actor
from dm4llm.models.objectives import (
    CarriesCheck,
    Condition,
    ItemStateCheck,
    Todo,
)
from dm4llm.models.primitives import Skills
from dm4llm.models.scenario import ActorState, Scenario
from dm4llm.models.world import Inventory, Item

REPO_ROOT = Path(__file__).resolve().parent.parent
EXAMPLE_SCENARIO = REPO_ROOT / "data" / "scenario" / "scenario.json"
#: Absolute, so the fixtures below do not depend on the working directory.
MAP_FILE = str(REPO_ROOT / "data" / "map.json")
ROOM_ID = "room_airlock_staging"


def scenario_path(name: str) -> Path:
    """A throwaway path inside a fresh temp directory."""
    return Path(tempfile.mkdtemp()) / name


def flare_gun() -> Item:
    return Item(id="item_flare_gun", desc="flare gun", weight=1.5)


def test_actor_state_round_trip_keeps_state():
    scenario = Scenario(
        map_path=MAP_FILE,
        actors=[
            ActorState(
                name="Maya",
                system="You are Maya.",
                skills=Skills(dexterity=14),
                inventory=Inventory(items={flare_gun().id: flare_gun()}),
                location=(2, 2),
                cell=(1, 2),
                max_steps=5,
                health=42,
                hunger=77,
                history=[{"role": "system", "content": "You are Maya."}],
            )
        ],
    )
    path = scenario_path("actor.json")
    scenario.save(path)

    reloaded = Scenario.load(path)
    state = reloaded.actors[0]
    assert reloaded.model_dump() == scenario.model_dump()
    assert state.name == "Maya"
    assert state.skills.dexterity == 14
    assert state.skills.strength == 10  # untouched default survives
    assert state.inventory.get("item_flare_gun").desc == "flare gun"
    assert state.location == (2, 2)
    assert state.cell == (1, 2)
    assert state.max_steps == 5
    assert (state.health, state.hunger) == (42, 77)


def test_unset_optional_fields_keep_actor_defaults():
    # A scenario that only knows about actors and prompts must not overwrite
    # the Actor's own defaults with None.
    state = ActorState(name="Maya", system="You are Maya.")
    assert state.location is None
    assert state.cell is None
    assert state.max_steps == 3
    assert state.health is None
    assert state.hunger is None

    actor = state.to_actor(client=None)
    assert actor.location == (0, 0)
    assert actor.cell is None
    assert actor.max_steps == 3
    assert actor.health == 100
    assert actor.hunger == 100
    assert actor.inventory.items == {}
    assert actor.history == [{"role": "system", "content": "You are Maya."}]


def test_saved_history_resumes_the_conversation():
    history = [
        {"role": "system", "content": "You are Maya."},
        {"role": "user", "content": "Where am I?"},
        {"role": "assistant", "content": "In the heat engine room."},
    ]
    state = ActorState(name="Maya", system="ignored", history=history)

    actor = state.to_actor(client=None)
    assert actor.history == history


def test_todos_and_conditions_survive_the_round_trip():
    scenario = Scenario(
        map_path=MAP_FILE,
        actors=[ActorState(name="Maya")],
        todos=[
            Todo(
                id="fix-heat-engine",
                title="Fix the heat engine",
                description="Restore the heat engine in the Heat Engine Room.",
                assigned_to=["Maya"],
                condition=Condition(
                    item_state=ItemStateCheck(
                        item_id="item_heat_engine", functional=True
                    )
                ),
            )
        ],
    )
    path = scenario_path("todos.json")
    scenario.save(path)

    condition = Scenario.load(path).todos[0].condition
    assert condition.item_state.item_id == "item_heat_engine"
    assert condition.item_state.functional is True
    # unset fields must still mean "don't care"
    assert condition.item_state.powered_on is None
    assert condition.carries is None


def test_setup_world_registers_scenario_state():
    scenario = Scenario(
        map_path=MAP_FILE,
        actors=[ActorState(name="Maya", location=(2, 2))],
        todos=[
            Todo(
                id="recover-flare-gun",
                title="Recover the flare gun",
                assigned_to=["Maya"],
                condition=Condition(
                    carries=CarriesCheck(actor="Maya", item_id="item_flare_gun")
                ),
            )
        ],
    )
    path = scenario_path("world.json")
    scenario.save(path)

    dm = setup_world(Scenario.load(path))
    maya = dm.resolve_actor("maya")
    assert dm.actor_names() == ["Maya"]
    assert isinstance(maya, Actor)
    assert maya.location == (2, 2)
    assert dm.map.coord_of(ROOM_ID) is not None
    assert list(dm.todos) == ["recover-flare-gun"]
    assert [todo.id for todo in dm.todos_for("Maya")] == ["recover-flare-gun"]
    assert not dm.scenario_complete()


def test_scenario_remembers_its_map():
    scenario = Scenario(map_path=MAP_FILE, actors=[ActorState(name="Maya")])
    path = scenario_path("mapped.json")
    scenario.save(path)

    reloaded = Scenario.load(path)
    assert reloaded.map_path == MAP_FILE
    # `load_map` reads the real map, not just the recorded path.
    assert reloaded.load_map().coord_of(ROOM_ID) is not None


def test_example_scenario_is_playable():
    assert EXAMPLE_SCENARIO.is_file(), f"missing example: {EXAMPLE_SCENARIO}"

    scenario = Scenario.load(EXAMPLE_SCENARIO)
    assert [state.name for state in scenario.actors] == ["Maya", "Elias"]
    assert scenario.todos, "the example should demonstrate at least one todo"
    assert all(state.system for state in scenario.actors)

    # The example plays on the shipped map, and every actor has a room to
    # stand in with every todo assigned to a known actor.
    dm = setup_world(scenario)
    assert scenario.map_path == "data/map.json"
    assert dm.map.coord_of(ROOM_ID) is not None
    assert dm.actor_names() == ["Maya", "Elias"]
    for actor in dm.actors.values():
        assert dm.map.get_room(*actor.location) is not None, actor.name
    for todo in scenario.todos:
        dm.get_todo(todo.id)
        assert all(
            dm.resolve_actor(assignee) is not None
            for assignee in todo.assigned_to
        ), todo.id
    # Nothing in the example is already satisfied, so the game has a goal.
    assert not dm.scenario_complete()


def test_scenario_without_actors_is_rejected():
    path = scenario_path("empty.json")
    Scenario(map_path=MAP_FILE, actors=[]).save(path)

    try:
        setup_world(Scenario.load(path))
    except SystemExit as exc:
        assert "defines no actors" in str(exc)
    else:
        raise AssertionError("an actorless scenario should be rejected")


def test_todo_for_unknown_actor_is_rejected():
    path = scenario_path("unknown-actor.json")
    Scenario(
        map_path=MAP_FILE,
        actors=[ActorState(name="Maya")],
        todos=[
            Todo(
                id="ghost-task",
                title="Ghost task",
                assigned_to=["Ghost"],
                condition=Condition(
                    carries=CarriesCheck(
                        actor="Ghost", item_id="item_flare_gun"
                    )
                ),
            )
        ],
    ).save(path)

    try:
        setup_world(Scenario.load(path))
    except SystemExit as exc:
        assert "unknown actor" in str(exc)
    else:
        raise AssertionError("a todo for an unknown actor should be rejected")


def test_malformed_scenario_is_rejected():
    path = scenario_path("malformed.json")
    path.write_text('{"actors": [{"name": "Maya", "location": "nowhere"}]}')

    try:
        Scenario.load(path)
    except SystemExit as exc:
        assert "Invalid scenario" in str(exc)
    else:
        raise AssertionError("malformed scenario JSON should be rejected")


def test_condition_with_custom_callable_is_not_json_safe():
    # Documented limitation: `custom` holds a raw callable, so a todo using it
    # cannot be persisted until it becomes a named, registry-looked-up check.
    todo = Todo(
        id="special",
        title="Special",
        assigned_to=["Maya"],
        condition=Condition(custom=lambda dm: True),
    )
    scenario = Scenario(actors=[ActorState(name="Maya")], todos=[todo])

    try:
        scenario.model_dump_json()
    except Exception as exc:  # noqa: BLE001 - pydantic raises on callables
        assert "serialize" in str(exc).lower() or "custom" in str(exc)
    else:
        raise AssertionError("custom callables should not be JSON-serializable")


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
