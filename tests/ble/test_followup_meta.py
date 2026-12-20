"""Semantic damage in an otherwise parseable local metadata file."""

import json
import pytest
from tests.ble.test_system_mesh import build_store
from unihome.transports.esphome_mesh.state import MeshStateStore


@pytest.mark.parametrize("bad", ["address", "devices", "rule", "control"])
async def test_preserve_invalid_metadata(tmp_path, bad):
    prior = build_store(tmp_path, 2)
    doc = json.loads(prior.meta_path.read_bytes())
    if bad == "address":
        doc["devices"][1]["pri_address"] = "unknown"
    elif bad == "devices":
        doc["devices"] = {row["did"]: row for row in doc["devices"]}
    elif bad == "rule":
        doc["devices"][1]["learned_rules"][0]["piid"] = None
    old = json.dumps(doc).encode()
    prior.meta_path.write_bytes(old)
    try:
        current = MeshStateStore(prior.path)
    except (ValueError, TypeError) as e:
        print("load", bad, type(e).__name__)
        raise
    current.update_proxy_health_seeds({"proxy": {"rtt_ms": 300}}, schedule=False)
    await current.flush()
    unchanged = prior.meta_path.read_bytes() == old
    print(
        "load",
        bad,
        "devices",
        len(current.devices),
        "marked",
        current.meta_corrupted,
        "file preserved",
        unchanged,
    )
    if bad == "control":
        assert not current.meta_corrupted and len(current.devices) == 2 and not unchanged
    else:
        assert unchanged or len(current.devices) == 2
