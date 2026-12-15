"""Async/sync O(1) lookup fallback against public ``elvin-li/miot-catalog`` shards."""

from __future__ import annotations

import asyncio
import hashlib
import json
import time
import urllib.parse
from pathlib import Path
from typing import Any

CATALOG_REPO = "elvin-li/miot-catalog"
SHARD_URLS = (
    f"https://raw.githubusercontent.com/{CATALOG_REPO}/main/dist/v1/shards/{{bucket}}.json",
    f"https://cdn.jsdelivr.net/gh/{CATALOG_REPO}@main/dist/v1/shards/{{bucket}}.json",
)
_MAX_SHARD_BYTES = 512 * 1024
_DEFAULT_TTL_S = 86_400.0


def shard_bucket(model: str) -> str:
    """Return the deterministic two-hex-char SHA-256 shard bucket for *model*."""
    return hashlib.sha256(model.strip().lower().encode("utf-8")).hexdigest()[:2]


def community_catalog_pr_url(model: str = "", urn: str = "") -> str:
    """Return the public ``elvin-li/miot-catalog`` issue/PR link for missing or tuned devices."""
    params = {"template": "device_adaptation.yml"}
    if model:
        params["model"] = model
    if urn:
        params["urn"] = urn
    return f"https://github.com/{CATALOG_REPO}/issues/new?{urllib.parse.urlencode(params)}"


def _extract_entry(shard_doc: Any, m_low: str) -> dict[str, Any] | None:
    if not isinstance(shard_doc, dict):
        return None
    models = shard_doc.get("models")
    if not isinstance(models, dict):
        return None
    entry = models.get(m_low)
    if not isinstance(entry, dict):
        for k, v in models.items():
            if isinstance(k, str) and k.lower() == m_low and isinstance(v, dict):
                entry = v
                break
    if not isinstance(entry, dict):
        return None
    dt_name = str(entry.get("dt") or "")
    profiles = shard_doc.get("profiles") or {}
    profile = profiles.get(dt_name) if dt_name and isinstance(profiles, dict) else None
    return {
        "model": m_low,
        **entry,
        "profile": profile,
        "pr_url": community_catalog_pr_url(m_low, str(entry.get("urn") or "")),
    }


def _read_cached_shard(cache_file: Path | None, ttl_s: float) -> dict[str, Any] | None:
    if cache_file is None or not cache_file.exists():
        return None
    try:
        if (time.time() - cache_file.stat().st_mtime) >= ttl_s:
            return None
        doc = json.loads(cache_file.read_text(encoding="utf-8"))
        return doc if isinstance(doc, dict) else None
    except Exception:
        return None


def _write_cached_shard(cache_file: Path | None, raw: bytes) -> None:
    if cache_file is None:
        return
    cache_file.parent.mkdir(parents=True, exist_ok=True)
    cache_file.write_bytes(raw)


async def async_fetch_remote_model_entry(
    model: str,
    session: Any,
    *,
    cache_dir: Path | None = None,
    timeout: float = 6.0,
    ttl_s: float = _DEFAULT_TTL_S,
) -> dict[str, Any] | None:
    """Resolve *model* non-blockingly via ``elvin-li/miot-catalog`` 256-way static shards."""
    import aiohttp

    m_low = model.strip().lower()
    if not m_low or "." not in m_low:
        return None
    bucket = shard_bucket(m_low)
    cache_file = (cache_dir / "miot_catalog_shards" / f"{bucket}.json") if cache_dir else None
    cached = await asyncio.to_thread(_read_cached_shard, cache_file, ttl_s)
    if cached is not None:
        return _extract_entry(cached, m_low)

    for tpl in SHARD_URLS:
        url = tpl.format(bucket=bucket)
        try:
            async with session.get(
                url,
                timeout=aiohttp.ClientTimeout(total=timeout),
                headers={"User-Agent": "unihome/remote-catalog"},
            ) as resp:
                if resp.status != 200:
                    continue
                raw = await resp.read()
                if len(raw) > _MAX_SHARD_BYTES:
                    continue
            parsed = await asyncio.to_thread(json.loads, raw.decode("utf-8"))
            if isinstance(parsed, dict) and isinstance(parsed.get("models"), dict):
                await asyncio.to_thread(_write_cached_shard, cache_file, raw)
                return _extract_entry(parsed, m_low)
        except Exception:
            continue
    return None
