"""Write the public interface to openapi.json. A test fails if the file is out of date."""

import json
from pathlib import Path

from payments.app import create_app
from payments.runtime import RuntimeSettings

TARGET = Path(__file__).resolve().parents[1] / "openapi.json"


def render() -> str:
    schema = create_app(RuntimeSettings("payments")).openapi()
    return json.dumps(schema, indent=2, sort_keys=True) + "\n"


if __name__ == "__main__":
    TARGET.write_text(render(), encoding="utf-8", newline="\n")
