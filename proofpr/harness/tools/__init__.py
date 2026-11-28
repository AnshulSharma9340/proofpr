"""Tool definitions and input validation.

Tool inputs stream eagerly, so the API does not validate them for us:
every input is checked against its schema before the tool runs.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable


class ToolError(Exception):
    """A tool failed in a way the agent should see and react to."""


@dataclass
class Tool:
    name: str
    description: str
    schema: dict
    handler: Callable[[dict], str]

    def spec(self) -> dict:
        return {
            "name": self.name,
            "description": self.description,
            "input_schema": self.schema,
            "eager_input_streaming": True,
        }


def obj(properties: dict, required: list[str] | None = None) -> dict:
    return {
        "type": "object",
        "properties": properties,
        "required": required or [],
        "additionalProperties": False,
    }


_TYPES = {
    "string": str,
    "integer": int,
    "number": (int, float),
    "boolean": bool,
    "object": dict,
    "array": list,
}


def validate(schema: dict, value: Any, path: str = "input") -> str | None:
    """Return an error message, or None when `value` matches `schema`."""
    expected = schema.get("type")
    if expected:
        py_type = _TYPES[expected]
        if expected in ("integer", "number") and isinstance(value, bool):
            return f"{path} must be {expected}"
        if not isinstance(value, py_type):
            return f"{path} must be {expected}"
    if "enum" in schema and value not in schema["enum"]:
        return f"{path} must be one of {schema['enum']}"
    if expected == "object":
        for key in schema.get("required", []):
            if key not in value:
                return f"{path}.{key} is required"
        props = schema.get("properties", {})
        if props:
            for key, sub in value.items():
                if key in props:
                    err = validate(props[key], sub, f"{path}.{key}")
                    if err:
                        return err
                elif schema.get("additionalProperties") is False:
                    return f"{path}.{key} is not an allowed field"
    if expected == "array" and "items" in schema:
        for i, item in enumerate(value):
            err = validate(schema["items"], item, f"{path}[{i}]")
            if err:
                return err
    return None
