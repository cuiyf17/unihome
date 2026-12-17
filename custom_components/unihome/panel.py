"""Sidebar panel: the single UniHome UI (vanilla web component, no build step)."""
from __future__ import annotations

import atexit
import contextlib
import hashlib
import logging
import shutil
import tempfile
from pathlib import Path

from homeassistant.core import HomeAssistant

from . import _util
from .const import DOMAIN, PANEL_ELEMENT, PANEL_ICON, PANEL_STATIC_URL, PANEL_TITLE, PANEL_URL_PATH
from .runtime import integration_version, reset_integration_version

_LOG = logging.getLogger(__name__)
FRONTEND_DIR = Path(__file__).parent / "frontend"
PANEL_FILE = "unihome-panel.js"
_ASSET_FILES = (
    PANEL_FILE, "i18n.js", "mdi-icons.js", "view-utils.js",
    "device-view.js", "ecosystems-view.js", "smartcore-view.js", "energy-view.js", "customizes-view.js", "migration-view.js",
    "root-view.js", "ai-view.js", "ai-i18n.js",
    # one file per UI language other than zh and en (those two are inside i18n.js / ai-i18n.js)
    "i18n-de.js", "i18n-es.js", "i18n-fr.js", "i18n-it.js", "i18n-ja.js", "i18n-nl.js",
    "i18n-pt.js", "i18n-pt-BR.js", "i18n-ru.js", "i18n-tr.js", "i18n-zh-Hant.js",
    "ai-i18n-de.js", "ai-i18n-es.js", "ai-i18n-fr.js", "ai-i18n-it.js", "ai-i18n-ja.js", "ai-i18n-nl.js",
    "ai-i18n-pt.js", "ai-i18n-pt-BR.js", "ai-i18n-ru.js", "ai-i18n-tr.js", "ai-i18n-zh-Hant.js",
)
_VERSION: str | None = None
_STATIC_ROOT: Path | None = None
_ALLOWED_ASSET_SET = frozenset(_ASSET_FILES)


def _get_static_root() -> Path:
    global _STATIC_ROOT
    if _STATIC_ROOT is None or not _STATIC_ROOT.is_dir():
        root = Path(tempfile.mkdtemp(prefix="unihome_static_"))
        atexit.register(shutil.rmtree, root, ignore_errors=True)
        _STATIC_ROOT = root
    return _STATIC_ROOT


def _sync_asset_dir(target_dir: Path) -> Path:
    """Populate target_dir exclusively with allowlisted files from _ASSET_FILES."""
    target_dir.mkdir(parents=True, exist_ok=True)
    for existing in list(target_dir.iterdir()):
        if existing.name not in _ALLOWED_ASSET_SET or not existing.is_file() or existing.is_symlink():
            if existing.is_dir() and not existing.is_symlink():
                shutil.rmtree(existing, ignore_errors=True)
            else:
                existing.unlink(missing_ok=True)
    for fname in _ASSET_FILES:
        src = FRONTEND_DIR / fname
        dst = target_dir / fname
        if src.is_file():
            try:
                if dst.is_file() and not dst.is_symlink():
                    s_st, d_st = src.stat(), dst.stat()
                    if s_st.st_size == d_st.st_size and s_st.st_mtime_ns == d_st.st_mtime_ns:
                        continue
            except OSError:
                pass
            shutil.copy2(src, dst)
        else:
            dst.unlink(missing_ok=True)
    return target_dir


def _prepare_static_dirs(ver: str, need_base: bool, need_ver: bool) -> tuple[Path | None, Path | None]:
    root = _get_static_root()
    base_dir = _sync_asset_dir(root / "live") if need_base else None
    ver_dir = _sync_asset_dir(root / f"v_{ver}") if need_ver else None
    return base_dir, ver_dir


def _version() -> str:
    global _VERSION
    if _VERSION is not None:
        return _VERSION
    base = integration_version()
    try:
        h = hashlib.sha256()
        found = False
        for fname in _ASSET_FILES:
            p = FRONTEND_DIR / fname
            if p.is_file():
                h.update(p.read_bytes())
                found = True
        _VERSION = f"{base}-{h.hexdigest()[:8]}" if found else base
    except Exception:
        _VERSION = base
    return _VERSION


async def async_register_panel(hass: HomeAssistant) -> None:
    data = hass.data.setdefault(DOMAIN, {})
    ver = _VERSION if _VERSION is not None else await _util.run_blocking(hass, _version)
    static_paths: set[str] = data.setdefault("static_paths", set())
    if data.get("static_registered"):
        static_paths.add(PANEL_STATIC_URL)
    ver_path = f"{PANEL_STATIC_URL}/{ver}"
    need_base = PANEL_STATIC_URL not in static_paths
    need_ver = ver_path not in static_paths
    to_register = []
    if need_base or need_ver:
        from homeassistant.components.http import StaticPathConfig

        base_dir, ver_dir = await _util.run_blocking(hass, _prepare_static_dirs, ver, need_base, need_ver)
        if base_dir is not None:
            to_register.append(StaticPathConfig(PANEL_STATIC_URL, str(base_dir), False))
        if ver_dir is not None:
            to_register.append(StaticPathConfig(ver_path, str(ver_dir), True))
    if to_register:
        await hass.http.async_register_static_paths(to_register)
        static_paths.update(cfg.url_path for cfg in to_register)
        data["static_registered"] = True
    mod_url = f"{PANEL_STATIC_URL}/{ver}/{PANEL_FILE}"
    old_extra = data.get("extra_js_url")
    if old_extra != mod_url:
        from homeassistant.components import frontend

        if old_extra:
            with contextlib.suppress(KeyError):
                frontend.remove_extra_js_url(hass, old_extra)
        with contextlib.suppress(KeyError):
            frontend.add_extra_js_url(hass, mod_url)
            data["extra_js_url"] = mod_url
    if data.get("panel_registered"):
        if data.get("panel_ver") == ver:
            return
        from homeassistant.components import frontend

        frontend.async_remove_panel(hass, PANEL_URL_PATH)
    from homeassistant.components import panel_custom

    await panel_custom.async_register_panel(
        hass,
        webcomponent_name=PANEL_ELEMENT,
        frontend_url_path=PANEL_URL_PATH,
        module_url=f"{PANEL_STATIC_URL}/{ver}/{PANEL_FILE}",
        sidebar_title=PANEL_TITLE,
        sidebar_icon=PANEL_ICON,
        require_admin=True,
        config={},
    )
    data["panel_registered"] = True
    data["panel_ver"] = ver


def async_unregister_panel(hass: HomeAssistant) -> None:
    global _VERSION
    _VERSION = None
    reset_integration_version()
    data = hass.data.get(DOMAIN, {})
    data.pop("panel_ver", None)
    old_extra = data.pop("extra_js_url", None)
    if old_extra:
        from homeassistant.components import frontend

        with contextlib.suppress(KeyError):
            frontend.remove_extra_js_url(hass, old_extra)
    if not data.pop("panel_registered", False):
        return
    from homeassistant.components import frontend

    frontend.async_remove_panel(hass, PANEL_URL_PATH)
