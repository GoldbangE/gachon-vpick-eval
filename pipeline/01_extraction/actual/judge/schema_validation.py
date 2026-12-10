"""Pure JSON schema check extracted from codex_capability_screen.py."""


def validate_schema(value, schema, where="root"):
    typ = schema["type"]
    if typ == "object":
        if not isinstance(value, dict) or set(value) != set(schema["properties"]):
            raise ValueError(f"{where}: wrong fields")
        for k, s in schema["properties"].items():
            validate_schema(value[k], s, where + "." + k)
    elif typ == "array":
        if not isinstance(value, list):
            raise ValueError(f"{where}: expected list")
        for i, v in enumerate(value):
            validate_schema(v, schema["items"], f"{where}[{i}]")
    elif typ == "string":
        if not isinstance(value, str) or ("enum" in schema and value not in schema["enum"]):
            raise ValueError(f"{where}: wrong string or choice")
    elif typ == "integer":
        if type(value) is not int:
            raise ValueError(f"{where}: expected integer")
    elif typ == "boolean":
        if type(value) is not bool:
            raise ValueError(f"{where}: expected boolean")
