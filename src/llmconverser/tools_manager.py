import inspect
import json
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, get_type_hints

from loguru import logger

# Map Python primitive types to JSON Schema types
TYPE_MAP: dict[type, str] = {
    str: "string",
    int: "integer",
    float: "number",
    bool: "boolean",
    list: "array",
    dict: "object",
}


@dataclass
class Tool:
    name: str
    description: str
    func: Callable[..., Any]
    parameters_schema: dict[str, Any]

    def to_schema(self) -> dict[str, Any]:
        """Returns standard OpenAI/llama.cpp function schema."""
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters_schema,
            },
        }

    def __call__(self, *args, **kwargs):
        return self.func(*args, **kwargs)


class ToolManager:
    def __init__(self):
        self._tools: dict[str, Tool] = {}

    def register(
        self,
        name: str | None = None,
        description: str | None = None,
    ) -> Callable[[Callable], Callable]:
        """Decorator to register a function as an LLM tool."""

        def decorator(func: Callable) -> Callable:
            tool_name = name or func.__name__
            tool_desc = (description or inspect.getdoc(func) or "").strip()
            schema = self._generate_schema(func)

            tool = Tool(
                name=tool_name,
                description=tool_desc,
                func=func,
                parameters_schema=schema,
            )
            self._tools[tool_name] = tool
            return func

        return decorator

    def get_tool(self, name: str) -> Tool | None:
        return self._tools.get(name)

    def get_schemas(self) -> list[dict[str, Any]]:
        """List of schemas ready to pass to llama.cpp / OpenAI API."""
        return [tool.to_schema() for tool in self._tools.values()]

    def execute_tool_calls(self, tool_calls, actor, dm):
        logger.debug(f"Total requested tool calls: {len(tool_calls)}")
        tool_responses = []
        for tool_call in tool_calls:
            logger.debug(f"Processing tool_call: {tool_call.id}")
            tool_output = self.execute_func(
                tool_call.function.name,
                tool_call.function.arguments | {"actor": actor, "dm": dm},
            )
            tool_responses.append(
                {"name": tool_call.function.name, "response": tool_output}
            )

        return tool_responses

    def execute_func(self, name: str, arguments_json: str | dict) -> Any:
        """Parses arguments and executes the registered tool."""
        if name not in self._tools:
            raise KeyError(f"Tool '{name}' not found.")

        kwargs = (
            json.loads(arguments_json)
            if isinstance(arguments_json, str)
            else arguments_json
        )
        return self._tools[name](**kwargs)

    def _generate_schema(self, func: Callable) -> dict[str, Any]:
        """Extracts signature and type annotations to build JSON schema."""
        sig = inspect.signature(func)
        type_hints = get_type_hints(func)

        properties: dict[str, dict[str, Any]] = {}
        required: list[str] = []

        for param_name, param in sig.parameters.items():
            # Skip varargs or kwargs
            if param.kind in (
                inspect.Parameter.VAR_POSITIONAL,
                inspect.Parameter.VAR_KEYWORD,
            ):
                continue

            # NOTE(burak): hardcoding them out of this for now.
            if param_name == "actor" or param_name == "dm":
                continue

            param_type = type_hints.get(param_name, str)
            json_type = TYPE_MAP.get(param_type, "string")

            param_meta: dict[str, Any] = {"type": json_type}

            if param.default is inspect.Parameter.empty:
                required.append(param_name)
            else:
                param_meta["default"] = param.default

            properties[param_name] = param_meta

        schema: dict[str, Any] = {
            "type": "object",
            "properties": properties,
        }
        if required:
            schema["required"] = required

        return schema


# initialize tool manager right away
TM = ToolManager()
