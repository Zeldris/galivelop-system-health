"""The part of JSON Schema that the schemas of gvsh use."""

import re

TYPES = {
    "object": dict,
    "array": list,
    "string": str,
    "integer": int,
    "number": (int, float),
    "boolean": bool,
    "null": type(None),
}


def problems(value, schema, root, path="$"):
    """What in `value` breaks `schema`, for the keywords that the schemas of gvsh use; any other is an error."""
    if "$ref" in schema:
        yield from problems(value, root["$defs"][schema["$ref"].removeprefix("#/$defs/")], root, path)
    types = schema.get("type", list(TYPES))
    if not any(isinstance(value, TYPES[name]) for name in ([types] if isinstance(types, str) else types)):
        yield f"{path}: {value!r} is not {types}"
        return
    for keyword, rule in schema.items():
        if keyword in ("$id", "$comment", "$defs", "$ref", "type", "additionalProperties"):
            continue
        elif keyword in ("required", "properties") and value is None:
            # They speak of objects only.
            continue
        elif keyword == "const":
            broken = value != rule
        elif keyword == "enum":
            broken = value not in rule
        elif keyword == "pattern":
            broken = not re.search(rule, value)
        elif keyword == "minLength":
            broken = len(value) < rule
        elif keyword == "minimum":
            broken = value is not None and value < rule
        elif keyword == "required":
            broken = not set(rule) <= set(value)
        elif keyword == "properties":
            broken = schema["additionalProperties"] is not False or not set(value) <= set(rule)
            for name in set(value) & set(rule):
                yield from problems(value[name], rule[name], root, f"{path}.{name}")
        elif keyword == "items":
            broken = False
            for index, item in enumerate(value):
                yield from problems(item, rule, root, f"{path}[{index}]")
        else:
            raise AssertionError(f"{path}: this test does not know {keyword!r}")
        if broken:
            yield f"{path}: {value!r} breaks {keyword} {rule!r}"
