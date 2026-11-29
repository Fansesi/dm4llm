import ast
import json
import readline
import rlcompleter
from typing import Any

from loguru import logger
from openai.types.chat.chat_completion_message_function_tool_call import (
    ChatCompletionMessageFunctionToolCall,
    Function,
)

from dm4llm.actor import Actor
from dm4llm.models.grid import DEFAULT_MAX_STEPS
from dm4llm.models.primitives import Skills
from dm4llm.models.world import Inventory
from dm4llm.tools import TM


def _eval_node(node: ast.AST) -> Any:
    """Safely evaluate literal nodes; return source code string for non-literals."""
    try:
        return ast.literal_eval(node)
    except ValueError:
        return ast.unparse(node)


def parse_function_call(call_str: str) -> dict[str, Any]:
    tree = ast.parse(call_str.strip(), mode="eval")
    call_node = tree.body

    if not isinstance(call_node, ast.Call):
        raise ValueError("Input string is not a valid function call.")

    func_name = ast.unparse(call_node.func)

    positional_args: list[Any] = []
    keyword_args: dict[str, Any] = {}

    for arg in call_node.args:
        if isinstance(arg, ast.Starred):
            positional_args.append(f"*{ast.unparse(arg.value)}")
        else:
            positional_args.append(_eval_node(arg))

    for kw in call_node.keywords:
        if kw.arg is None:
            # Handles **kwargs unpacking in the call
            keyword_args[f"**{ast.unparse(kw.value)}"] = None
        else:
            keyword_args[kw.arg] = _eval_node(kw.value)

    return {
        "name": func_name,
        "args": positional_args,
        "kwargs": keyword_args,
    }


class PlayerCLI:
    """Simple CLI interface for the player to communicate with the game."""

    def __init__(self):
        self.help_message = """help/h: for help\ntools/t: for available tools\nexit/q: for exit."""

        # Autocomplete with TAB
        completer = rlcompleter.Completer(
            {k: k for k in TM.get_all_tool_names()}
        )
        readline.set_completer(completer.complete)
        readline.parse_and_bind("tab: complete")

    def ask(self):
        while True:
            message = input("> ")
            if message in ("tools", "t"):
                logger.game(f"Available tools:\n{TM.present_tools()}")
                continue
            if message in ("help", "h"):
                logger.game(self.help_message)
                continue
            if message == "exit" or message == "q":
                logger.debug("Exit.")
                raise SystemExit()

            return message


class Player(Actor):
    def __init__(
        self,
        name: str = "Player",
        skills: Skills | None = None,
        inventory: Inventory | None = None,
        location: tuple[int, int] = (0, 0),
        cell: tuple[int, int] | None = None,
        max_steps: int = DEFAULT_MAX_STEPS,
        health: int | None = 100,
        hunger: int | None = 100,
        history: list[dict] | None = None,
    ):
        super().__init__(
            name=name,
            skills=skills,
            inventory=inventory,
            location=location,
            cell=cell,
            max_steps=max_steps,
            health=health,
            hunger=hunger,
            history=history,
            client=None,
        )
        self.cli = PlayerCLI()
        self._tc_id = 0

    def answer_tool(self, user_content: str, dm):
        self.history.append({"role": "user", "content": user_content})
        self._dm_response_num += 1

        # Present the user with input()
        # TODO(burak): Maybe an interface for getting player input with mouse etc. later
        while True:
            try:
                metadata = parse_function_call(self.cli.ask())
                tool_call = ChatCompletionMessageFunctionToolCall(
                    id=str(self._tc_id),
                    function=Function(
                        name=metadata["name"],
                        arguments=json.dumps(metadata["kwargs"]),
                    ),
                    type="function",
                )
                tool_response = TM.execute_tool_calls([tool_call], self, dm)
                player_entry = {
                    "role": "player",
                    "content": "",
                    "tool_calls": [
                        {
                            "id": str(self._tc_id),
                            "type": "function",
                            "function": {
                                "name": metadata["name"],
                                # TODO(burak): no positional args for now
                                # NOTE(burak): in the model pipeline we have this as str
                                "arguments": json.dumps(metadata["kwargs"]),
                            },
                        }
                    ],
                }
                self.history.append(player_entry)
                self._tc_id += 1

                tool_entry = {
                    "role": "tool",
                    "tool_call_id": self._tc_id,
                    "name": metadata["name"],
                    # Content must be a string (serialize dicts to JSON if needed)
                    "content": json.dumps(tool_response[0])
                    if isinstance(tool_response[0], (dict, list))
                    else str(tool_response[0]),
                }
                self.history.append(tool_entry)

                return tool_response

            except Exception as e:
                logger.warning(
                    f"Error occurred while processing player turn: {e}"
                )
