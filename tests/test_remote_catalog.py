import asyncio
import hashlib
import json
from pathlib import Path

from unihome.core.customizes import remote_catalog


def test_unihome_remote_catalog_o1_shard_and_pr_url(tmp_path: Path) -> None:
    model = "yeelink.light.ceiling22"
    bucket = remote_catalog.shard_bucket(model)
    assert bucket == hashlib.sha256(model.encode()).hexdigest()[:2]
    pr_url = remote_catalog.community_catalog_pr_url(
        model, "urn:miot-spec-v2:device:light:0000A001:yeelink-ceiling22:1"
    )
    assert "elvin-li/miot-catalog" in pr_url and "yeelink.light.ceiling22" in pr_url

    cache_file = tmp_path / "miot_catalog_shards" / f"{bucket}.json"
    cache_file.parent.mkdir(parents=True, exist_ok=True)
    cache_file.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "bucket": bucket,
                "profiles": {
                    "light": {
                        "homekit": {"primary_service": "Lightbulb"},
                        "gemini_home": {"device_type": "action.devices.types.LIGHT"},
                    }
                },
                "models": {
                    model: {
                        "urn": "urn:miot-spec-v2:device:light:0000A001:yeelink-ceiling22:1",
                        "dt": "light",
                    }
                },
            }
        ),
        encoding="utf-8",
    )

    entry = asyncio.run(
        remote_catalog.async_fetch_remote_model_entry(model, session=None, cache_dir=tmp_path)
    )
    assert entry is not None
    assert entry["urn"] == "urn:miot-spec-v2:device:light:0000A001:yeelink-ceiling22:1"
    assert entry["profile"]["homekit"]["primary_service"] == "Lightbulb"
    assert entry["profile"]["gemini_home"]["device_type"] == "action.devices.types.LIGHT"

    from unihome.core.spec import HttpSpecFetcher

    fetcher = HttpSpecFetcher(session=None)
    fetched = asyncio.run(fetcher.fetch_catalog_entry(model, cache_dir=tmp_path))
    assert fetched is not None and fetched["urn"] == entry["urn"]


def test_unihome_remote_catalog_compact_v2_shard_and_profiles(tmp_path: Path) -> None:
    model = "yeelink.light.ceiling22"
    bucket = remote_catalog.shard_bucket(model)
    shards_dir = tmp_path / "miot_catalog_shards"
    shards_dir.mkdir(parents=True, exist_ok=True)
    (shards_dir / "profiles.json").write_text(
        json.dumps(
            {
                "schema_version": 1,
                "profiles": {
                    "light": {
                        "homekit": {"primary_service": "Lightbulb"},
                        "gemini_home": {"device_type": "action.devices.types.LIGHT"},
                    }
                },
            }
        ),
        encoding="utf-8",
    )
    (shards_dir / f"{bucket}.json").write_text(
        json.dumps(
            {
                "schema_version": 2,
                "bucket": bucket,
                "profiles_url": "dist/v1/profiles.json",
                "p": "urn:miot-spec-v2:device:",
                "models": {
                    model: {
                        "u": "light:0000A001:~:1",
                        "v": 1,
                    }
                },
            }
        ),
        encoding="utf-8",
    )
    entry = asyncio.run(
        remote_catalog.async_fetch_remote_model_entry(model, session=None, cache_dir=tmp_path)
    )
    assert entry is not None
    assert entry["urn"] == "urn:miot-spec-v2:device:light:0000A001:yeelink-ceiling22:1"
    assert entry["dt"] == "light"
    assert "u" not in entry
    assert entry["profile"]["homekit"]["primary_service"] == "Lightbulb"
    assert entry["profile"]["gemini_home"]["device_type"] == "action.devices.types.LIGHT"
