"""HTTP API blueprints and form parsing."""


def parse_int(value, default, minimum=None, maximum=None):
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return default
    if minimum is not None:
        parsed = max(minimum, parsed)
    return min(maximum, parsed) if maximum is not None else parsed


def json_body() -> dict:
    """Return a JSON object for admin forms, falling back to an empty mapping."""
    from flask import request

    data = request.get_json(silent=True)
    return data if isinstance(data, dict) else {}
