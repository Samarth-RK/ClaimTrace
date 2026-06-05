# Shared pytest fixtures. Phase-specific fixtures are added as phases are built.
import json
from pathlib import Path

import pytest

FIXTURES_DIR = Path(__file__).parent / "fixtures"


@pytest.fixture
def load_fixture():
    """Load a JSON fixture file from tests/fixtures/."""

    def _load(filename: str) -> dict:
        with open(FIXTURES_DIR / filename, encoding="utf-8") as f:
            return json.load(f)

    return _load
