"""Actor-assigned tasks whose completion is verified by the DungeonMaster.

The LLM controlling an actor may inspect its tasks but can never mark them
complete; only the DungeonMaster transitions a task from OPEN to DONE once the
task's Condition holds.
"""

from enum import Enum

from pydantic import BaseModel

from llmconverser.conditions import Condition


class TodoStatus(str, Enum):
    """Lifecycle of an actor-assigned task.

    Transitions are made only by the DungeonMaster after it verifies a task's
    ending condition; the LLM controlling the assigned actor can never set it.
    """

    OPEN = "open"
    DONE = "done"


class Todo(BaseModel):
    """A task assigned to a single actor, verified by the DungeonMaster.

    The actor may inspect the task but can never mark it complete. Completion
    is decided by the DungeonMaster once ``condition`` holds.
    """

    id: str
    title: str
    description: str = ""
    assigned_to: str
    required: bool = True
    condition: Condition
    status: TodoStatus = TodoStatus.OPEN
    completed_at_round: int | None = None
