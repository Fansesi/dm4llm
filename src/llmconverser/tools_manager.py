import inspect
import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from enum import Enum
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


def _parse_docstring_args(docstring: str) -> dict[str, str]:
    """Extract a lightweight Google-style 'Args:' section from a docstring.

    Each argument is documented on its own indented line as 'name: text'.
    Wrapped continuation lines are appended to the current argument. Parsing
    stops at the first non-indented line after the section (e.g. 'Returns:').
    """
    descriptions: dict[str, str] = {}
    if not docstring:
        return descriptions

    lines = docstring.splitlines()
    in_args = False
    current: str | None = None
    for raw in lines:
        stripped = raw.strip()
        if not in_args:
            if stripped == "Args:":
                in_args = True
            continue
        if not stripped:
            continue
        if raw and not raw[0].isspace():
            break

        match = re.match(r"(\w+):\s*(.*)", stripped)
        if match:
            current = match.group(1)
            descriptions[current] = match.group(2)
        elif current is not None:
            descriptions[current] += " " + stripped
    return descriptions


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
            docstring = inspect.getdoc(func) or ""
            tool_desc = (description or docstring).strip()
            schema = self._generate_schema(
                func, _parse_docstring_args(docstring)
            )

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
                json.loads(tool_call.function.arguments)
                | {"actor": actor, "dm": dm},
            )
            tool_responses.append(
                {"name": tool_call.function.name, "response": tool_output}
            )

        return tool_responses

    def execute_func(self, name: str, arguments_json: str | dict) -> Any:
        """Parses arguments and executes the registered tool."""
        if name not in self._tools:
            raise KeyError(f"Tool '{name}' not found.")

        tool = self._tools[name]
        kwargs = (
            json.loads(arguments_json)
            if isinstance(arguments_json, str)
            else dict(arguments_json)
        )
        kwargs = self._coerce_arguments(tool.func, kwargs)
        return tool(**kwargs)

    def _coerce_arguments(
        self, func: Callable, kwargs: dict[str, Any]
    ) -> dict[str, Any]:
        """Coerce incoming JSON values to the tool's annotated parameter types."""
        type_hints = get_type_hints(func)
        coerced = dict(kwargs)
        for key, value in kwargs.items():
            expected = type_hints.get(key)
            if expected is not None:
                coerced[key] = self._coerce_value(value, expected)
        return coerced

    def _coerce_value(self, value: Any, expected: type) -> Any:
        """Map a string/int onto an Enum member when the annotation expects one."""
        if isinstance(expected, type) and issubclass(expected, Enum):
            if isinstance(value, str):
                for member in expected:
                    if member.name == value:
                        return member
                for member in expected:
                    if member.name.lower() == value.lower():
                        return member
                # Leave unmatched values untouched so the tool can explain them.
                return value
            if isinstance(value, int):
                try:
                    return expected(value)
                except ValueError:
                    return value
        return value

    def _generate_schema(
        self, func: Callable, param_descriptions: dict[str, str] | None = None
    ) -> dict[str, Any]:
        """Extracts signature and type annotations to build JSON schema."""
        param_descriptions = param_descriptions or {}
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
            if isinstance(param_type, type) and issubclass(param_type, Enum):
                param_meta: dict[str, Any] = {
                    "type": "string",
                    "enum": [member.name for member in param_type],
                }
            else:
                param_meta = {"type": TYPE_MAP.get(param_type, "string")}

            description = param_descriptions.get(param_name)
            if description:
                param_meta["description"] = description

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
