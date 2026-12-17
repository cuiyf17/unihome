import importlib.util
import json
import sys
from pathlib import Path

if importlib.util.find_spec("homeassistant") is None:
    _ha_stubs = str(Path(__file__).resolve().parents[1] / "ha" / "stubs")
    if _ha_stubs not in sys.path:
        sys.path.insert(0, _ha_stubs)

import pytest

from unihome.core.spec import DeviceSpec, parse_spec

FIXTURES = Path(__file__).parent / "fixtures"


def load_doc(name: str) -> dict:
    return json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))


def load_spec(name: str) -> DeviceSpec:
    return parse_spec(load_doc(name))


@pytest.fixture
def doc():
    return load_doc


@pytest.fixture
def spec():
    return load_spec
