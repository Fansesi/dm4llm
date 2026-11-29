# dm4llm/models/scenario.py
from pathlib import Path

from pydantic import BaseModel, Field, ValidationError

from dm4llm.models.grid import DEFAULT_MAX_STEPS
from dm4llm.models.objectives import Todo
from dm4llm.models.primitives import Skills
from dm4llm.models.world import Event, Inventory, Map


class ActorState(BaseModel):
    """Everything about an Actor worth persisting. Runtime deps are dropped."""

    name: str
    system: str = ""
    skills: Skills = Field(default_factory=Skills)
    inventory: Inventory = Field(default_factory=Inventory)
    location: tuple[int, int] | None = Field(default=None)
    cell: tuple[int, int] | None = Field(default=None)
    max_steps: int = Field(default=DEFAULT_MAX_STEPS, ge=0)
    health: int | None = Field(default=None)
    hunger: int | None = Field(default=None)
    history: list[dict] | None = Field(default=None)
    is_player: bool = Field(default=False)

    @classmethod
    def from_actor(cls, actor) -> "ActorState":
        return cls(
            name=actor.name,
            system=actor.history[0]["content"] if actor.history else "",
            skills=actor.skills,
            inventory=actor.inventory,
            health=actor.health,
            hunger=actor.hunger,
            location=tuple(actor.location),
            cell=actor.cell,
            max_steps=actor.max_steps,
            history=actor.history,
        )

    def to_actor(self, client):
        if not self.is_player:
            from dm4llm.actor import Actor

            return Actor(
                client=client,
                name=self.name,
                system=self.system,
                skills=self.skills,
                inventory=self.inventory,
                location=self.location or (0, 0),
                cell=self.cell,
                max_steps=self.max_steps,
                health=self.health,
                hunger=self.hunger,
                history=self.history,
            )
        else:
            from dm4llm.player import Player

            return Player(
                name=self.name,
                skills=self.skills,
                inventory=self.inventory,
                location=self.location or (0, 0),
                cell=self.cell,
                max_steps=self.max_steps,
                health=self.health,
                hunger=self.hunger,
                history=self.history,
            )


class Scenario(BaseModel):
    """A playable scenario: the map it runs in, its actors and their todos."""

    map_path: str = "data/map.json"
    actors: list[ActorState] = Field(default_factory=list)
    todos: list[Todo] = Field(default_factory=list)
    events: list[Event] = Field(default_factory=list)
    turn_per_day: int = Field(default=24)
    # set these tools specifically
    include_tools: list[str] = Field(default_factory=list)
    # ignore these and keep the rest
    ignore_tools: list[str] = Field(default_factory=list)

    def save(self, path: str | Path) -> None:
        Path(path).write_text(self.model_dump_json(indent=2), encoding="utf-8")

    @classmethod
    def load(cls, path: str | Path) -> "Scenario":
        path = Path(path)
        try:
            return cls.model_validate_json(path.read_text(encoding="utf-8"))
        except ValidationError as exc:
            raise SystemExit(f"Invalid scenario '{path}':\n{exc}") from exc
        except OSError as exc:
            raise SystemExit(f"Cannot read scenario '{path}': {exc}") from exc

    def load_map(self) -> Map:
        """The world map this scenario plays in."""
        return Map.load(self.map_path)
