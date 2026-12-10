"""Structural validation only: never rewrite claims or confidence labels."""
import math


def validate_format(value, schema, path='$'):
    kind = schema['type']
    valid = {
        'object': isinstance(value, dict),
        'array': isinstance(value, list),
        'string': isinstance(value, str),
        'number': type(value) in (int, float) and math.isfinite(value),
        'boolean': type(value) is bool,
    }.get(kind, False)
    if not valid:
        raise ValueError(f'{path}: expected {kind}')
    if 'enum' in schema and value not in schema['enum']:
        raise ValueError(f'{path}: invalid enum value {value!r}')
    if kind == 'object':
        props = schema['properties']
        missing = set(schema.get('required', [])) - value.keys()
        extra = value.keys() - props.keys()
        if missing or (extra and schema.get('additionalProperties') is False):
            raise ValueError(f'{path}: missing={sorted(missing)}, extra={sorted(extra)}')
        for key, item in value.items():
            if key in props:
                validate_format(item, props[key], f'{path}.{key}')
    elif kind == 'array':
        for index, item in enumerate(value):
            validate_format(item, schema['items'], f'{path}[{index}]')

