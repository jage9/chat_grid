"""Keep generated contract diffs bounded to one labelled case per line."""

import json


def rows_json(rows: list[dict]) -> str:
    """Preserve real JSON values without duplicating thousands of indentation lines."""
    return (
        "[\n"
        + ",\n".join(
            "  " + json.dumps(row, ensure_ascii=False, separators=(",", ":"))
            for row in rows
        )
        + "\n]\n"
    )


def schemas_json(schemas: dict[str, dict]) -> str:
    """Put each registered packet schema on its own stable, reviewable line."""
    return (
        "{\n"
        + ",\n".join(
            "  "
            + json.dumps(key)
            + ":"
            + json.dumps(value, ensure_ascii=False, separators=(",", ":"))
            for key, value in schemas.items()
        )
        + "\n}\n"
    )
