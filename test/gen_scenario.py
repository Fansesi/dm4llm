"""Generate the example scenario shipped in data/scenario/scenario.json.

    uv run python test/gen_scenario.py

The actor prompts come from the demo definitions in ``dm4llm.actor``; the
objectives are authored below. Regenerate after touching either, or edit the
JSON directly -- it is the file the game actually loads.
"""

import os
import sys
import textwrap
from pathlib import Path

sys.path.insert(
    0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src")
)

from dm4llm.actor import create_actors
from dm4llm.models.objectives import (
    CarriesCheck,
    Condition,
    ItemStateCheck,
    Todo,
)
from dm4llm.models.scenario import ActorState, Scenario
from dm4llm.tools import TM

REPO_ROOT = Path(__file__).resolve().parent.parent
OUTPUT = REPO_ROOT / "data" / "scenario" / "scenario.json"

# Which map the example is played on, relative to the repo root.
MAP_PATH = "data/map.json"

# Starting rooms per demo actor; kept next to the demo prompts in actor.py.
START_LOCATIONS = {"maya": (2, 2), "elias": (3, 0)}


def prompt(actor) -> str:
    """The actor's system prompt, dedented so the JSON stays readable.

    The first line sits flush in actor.py while the body is indented, so the
    whole block is shifted first to give ``dedent`` a common prefix.
    """
    return textwrap.dedent("    " + actor.history[0]["content"]).strip()


def example_todos() -> list[Todo]:
    """The demo objectives; both need real work, so the game keeps going.

    A ``fix-heat-engine`` todo would be satisfied the moment it is checked:
    the engine is functional in the map data and Scenario cannot persist the
    broken item state that used to make it a task in the first place.
    """
    return [
        Todo(
            id="locate-flare-gun",
            title="Recover the flare gun",
            description=(
                "Bring the flare gun from the Airlock Staging area so it can "
                "be used for emergency signalling."
            ),
            assigned_to=["Elias"],
            required=True,
            condition=Condition(
                carries=CarriesCheck(actor="Elias", item_id="item_flare_gun")
            ),
        ),
        Todo(
            id="use-hf-transceiver",
            title="Use the hf-transceiver",
            description=(
                "Use the hf-transceiver in Radio Comms to get information "
                "from abroad."
            ),
            assigned_to=["Maya"],
            required=True,
            condition=Condition(
                item_state=ItemStateCheck(
                    item_id="item_hf_transceiver", used=True
                )
            ),
        ),
    ]


def build_example() -> Scenario:
    """Snapshot the demo game (prompts from actor.py) into a Scenario."""
    maya, elias = create_actors(TM)

    actors = [
        ActorState(
            name=actor.name,
            system=prompt(actor),
            skills=actor.skills,
            inventory=actor.inventory,
            location=START_LOCATIONS[actor.name.lower()],
            health=actor.health,
            hunger=actor.hunger,
        )
        for actor in (maya, elias)
    ]
    return Scenario(map_path=MAP_PATH, actors=actors, todos=example_todos())


def main():
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    scenario = build_example()
    scenario.save(OUTPUT)
    # Fail loudly here rather than shipping a scenario that cannot be loaded.
    Scenario.load(OUTPUT).load_map()
    print(f"Wrote {OUTPUT}")


if __name__ == "__main__":
    main()
