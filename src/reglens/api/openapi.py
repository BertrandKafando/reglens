"""Write the API's OpenAPI schema to a file (input of the web chat's type generation).

uv run python -m reglens.api.openapi web/openapi.json
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from reglens.api.app import create_app


def main(path: str) -> None:
    schema = create_app().openapi()
    Path(path).write_text(json.dumps(schema, indent=2, sort_keys=True) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "web/openapi.json")
