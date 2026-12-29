"""Settings, read from the environment first and then from the .env file."""

import os
from pathlib import Path

ENV_FILE = Path(__file__).parents[1] / ".env"


def get(name, default=None):
    value = os.environ.get(name)
    if value:
        return value
    if ENV_FILE.exists():
        for line in ENV_FILE.read_text(encoding="utf-8-sig").splitlines():
            key, sign, value = line.partition("=")
            if sign and key.strip() == name and value.strip():
                return value.strip().strip("'\"")
    return default
