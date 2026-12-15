"""Release packaging: versions agree, HACS files are valid, the zip is installable."""
from __future__ import annotations

import importlib.util
import json
import re
import shutil
import sys
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
MANIFEST = ROOT / "custom_components" / "unihome" / "manifest.json"


def _load(name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def build():
    return _load("build_release_zip")


def test_versions_agree():
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert re.search(rf'^version = "{re.escape(manifest["version"])}"$', pyproject, re.M)
    changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    assert f"## [{manifest['version']}]" in changelog


def test_manifest_has_what_hassfest_and_hacs_need():
    m = json.loads(MANIFEST.read_text(encoding="utf-8"))
    for key in ("domain", "name", "codeowners", "documentation", "issue_tracker",
                "iot_class", "version", "config_flow", "integration_type"):
        assert key in m, key
    keys = list(m)
    assert keys[:2] == ["domain", "name"]
    assert keys[2:] == sorted(keys[2:])  # hassfest wants sorted keys after domain, name
    assert m["codeowners"] and all(c.startswith("@") for c in m["codeowners"])


def test_hacs_json():
    h = json.loads((ROOT / "hacs.json").read_text(encoding="utf-8"))
    assert h["name"] == "UniHome — Local Multi-Ecosystem Smart Home"
    assert h["zip_release"] is True and h["filename"] == "unihome.zip"
    assert re.fullmatch(r"\d{4}\.\d+\.\d+", h["homeassistant"])
    assert (ROOT / "info.md").is_file()
    brand = ROOT / "custom_components" / "unihome" / "brand"
    assert (brand / "icon.png").is_file() and (brand / "logo.png").is_file()


def test_zip_layout_and_stamped_manifest(build, tmp_path):
    version = build.manifest_version()
    out = build.build(f"v{version}", tmp_path / "unihome.zip")
    with zipfile.ZipFile(out) as z:
        names = set(z.namelist())
        assert "manifest.json" in names and "__init__.py" in names
        assert "_lib/unihome/__init__.py" in names
        assert "_lib/unihome/transports/cloud/account.py" in names
        assert "_lib/unihome/core/customizes/data/miot_customizes.json.gz" in names
        assert "_lib/unihome/core/customizes/data/miio2miot.json.gz" in names
        assert "_lib/unihome/core/customizes/data/spec_patches.json.gz" in names
        assert "_lib/unihome/core/customizes/data/miot_customizes.json" not in names
        assert not any(n.startswith("_lib/unihome/daemon/") for n in names)
        assert "_lib/unihome/cli/main.py" not in names and "_lib/unihome/cli/__main__.py" not in names
        assert "_lib/unihome/cli/migrate_cmd.py" in names
        assert not any(n.startswith(("custom_components", "/")) for n in names)
        assert not any("__pycache__" in n or n.endswith(".pyc") for n in names)
        stamped = json.loads(z.read("manifest.json"))
    assert stamped["requirements"] == ["cryptography>=41", "aiohttp>=3.9"]
    # the repository manifest stays unchanged
    assert json.loads(MANIFEST.read_text(encoding="utf-8"))["requirements"] == []


def test_unpacked_zip_resolves_vendored_unihome(build, tmp_path):
    import shutil
    import subprocess

    version = build.manifest_version()
    out = build.build(f"v{version}", tmp_path / "unihome.zip")
    integ = tmp_path / "ha_config" / "custom_components" / "unihome"
    integ.mkdir(parents=True)
    with zipfile.ZipFile(out) as z:
        z.extractall(integ)
    code = (
        "import importlib.util; "
        f"spec = importlib.util.spec_from_file_location('_bootstrap', {str(integ / '_bootstrap.py')!r}); "
        "mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod); "
        "assert mod.ensure_core_importable(); "
        "import unihome; from unihome.transports.cloud.account import new_client_id; "
        "from unihome.core.customizes import catalog, miio2miot, spec_patch, store; "
        f"assert unihome.__file__.startswith({str(integ / '_lib')!r}); "
        "assert new_client_id(); "
        "assert 'yl_bath_heater' in (store.load_customizes().model_options('yeelink.bhf_light.v13').get('exclude_miot_services') or ()); "
        "assert miio2miot.for_model('zhimi.fan.v3') is not None; "
        "assert spec_patch.load_patches().patches; "
        "assert len(catalog.load_market_index()[0]) > 10000"
    )
    proc = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr

    if shutil.which("node") is not None:
        fe = integ / "frontend"
        for js in sorted(fe.glob("*.js")):
            chk = subprocess.run(["node", "--check", str(js)], capture_output=True, text=True, timeout=30)
            assert chk.returncode == 0, f"{js.name}: {chk.stderr}"
        # panel_smoke.mjs validates demo.html wiring too; copy repo demo.html into tmp unpacked dir only
        shutil.copy2(ROOT / "custom_components" / "unihome" / "frontend" / "demo.html", fe / "demo.html")
        smoke = subprocess.run(
            [
                "node",
                "--import",
                str(ROOT / "tests" / "panel" / "dom_shim.mjs"),
                str(ROOT / "tests" / "panel" / "panel_smoke.mjs"),
                str(fe),
            ],
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert smoke.returncode == 0, smoke.stderr + smoke.stdout
        assert "panel smoke ok" in smoke.stdout


def test_unpacked_zip_overrides_stale_site_packages_unihome(build, tmp_path):
    """Regression for v0.1.15 upgrade crash: an older pip-installed ``unihome`` (without
    ``unihome.core.codes``) already imported or ahead on ``sys.path`` must not shadow ``_lib``."""
    import subprocess

    version = build.manifest_version()
    out = build.build(f"v{version}", tmp_path / "unihome.zip")
    integ = tmp_path / "ha_config" / "custom_components" / "unihome"
    integ.mkdir(parents=True)
    with zipfile.ZipFile(out) as z:
        z.extractall(integ)

    stale_site = tmp_path / "stale_deps"
    (stale_site / "unihome" / "core").mkdir(parents=True)
    (stale_site / "unihome" / "__init__.py").write_text("# stale 0.1.0\n", encoding="utf-8")
    (stale_site / "unihome" / "core" / "__init__.py").write_text("# no codes.py\n", encoding="utf-8")

    code = (
        "import importlib.util, sys; "
        f"sys.path.insert(0, {str(stale_site)!r}); "
        "import unihome, unihome.core; "
        f"spec = importlib.util.spec_from_file_location('_bootstrap', {str(integ / '_bootstrap.py')!r}); "
        "mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod); "
        "assert mod.ensure_core_importable(); "
        "from unihome.core.codes import CLOUD_REGIONS; "
        "import unihome as uh2; "
        f"assert uh2.__file__.startswith({str(integ / '_lib')!r}), uh2.__file__; "
        "assert 'cn' in CLOUD_REGIONS"
    )
    proc = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr


def test_source_copy_without_lib_imports_config_flow_cleanly(tmp_path):
    """Regression: installing Source code (zip) without _lib still loads config_flow and aborts with core_missing."""
    import shutil
    import subprocess

    ha_root = tmp_path / "ha_cfg"
    integ = ha_root / "custom_components" / "unihome"
    shutil.copytree(ROOT / "custom_components" / "unihome", integ)
    ha_stub_root = ROOT / "tests" / "ha" / "stubs"
    code = f"""
import importlib.abc, sys
_orig_finders = list(sys.meta_path)
class _OnlyNonUnihome(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname == "unihome" or fullname.startswith("unihome."):
            return None
        for f in _orig_finders:
            fn = getattr(f, "find_spec", None)
            if fn is not None:
                spec = fn(fullname, path, target)
                if spec is not None:
                    return spec
        return None
sys.meta_path[:] = [_OnlyNonUnihome()]
sys.path = [{str(ha_root)!r}, {str(ha_stub_root)!r}] + [
    p for p in sys.path if "unihome" not in p or "site-packages" in p
]
import custom_components.unihome as uh
import custom_components.unihome.config_flow as cf
assert uh.DOMAIN == "unihome"
assert cf.UniHomeConfigFlow
assert not cf.ensure_core_importable()
"""
    proc = subprocess.run([sys.executable, "-c", code], cwd=tmp_path, capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr


def test_zip_is_reproducible(build, tmp_path):
    tag = f"v{build.manifest_version()}"
    a = build.build(tag, tmp_path / "a.zip").read_bytes()
    b = build.build(tag, tmp_path / "b.zip").read_bytes()
    assert a == b


def test_tag_must_match_manifest(build, tmp_path):
    with pytest.raises(SystemExit):
        build.build("v9.9.9", tmp_path / "x.zip")


def test_changelog_section():
    sec = _load("changelog_section")
    text = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    body012 = sec.section("0.1.2", text)
    assert "xiaomi_home" in body012 and "client_id" in body012
    body011 = sec.section("0.1.1", text)
    assert "Receive Maximum" in body011 and "_lib/unihome/" in body011
    body = sec.section("0.1.0", text)
    assert body.startswith("First public version.")
    assert "## [" not in body
    with pytest.raises(SystemExit):
        sec.section("9.9.9", text)


def test_split_per_arch_zips_and_native_filtering(build, tmp_path, monkeypatch):
    tag = f"v{build.manifest_version()}"
    fake_integ = tmp_path / "unihome"
    shutil.copytree(
        build.INTEGRATION,
        fake_integ,
        ignore=shutil.ignore_patterns("_native", "__pycache__", ".pytest_cache"),
    )
    native_dir = fake_integ / "_native"
    native_dir.mkdir(parents=True, exist_ok=True)
    (native_dir / "linux_x86_64_musl.abi3.so").write_bytes(b"ELF-x86_64-musl")
    (native_dir / "darwin_arm64.abi3.so").write_bytes(b"MACH-arm64")

    monkeypatch.setattr(build, "INTEGRATION", fake_integ)
    assert build.available_native_tags() == ("darwin_arm64", "linux_x86_64_musl")

    dist_dir = tmp_path / "dist"
    outs = build.build_split_releases(tag, dist_dir)
    assert [p.name for p in outs] == [
        "unihome.zip",
        "unihome-darwin-arm64.zip",
        "unihome-linux-x86_64-musl.zip",
    ]

    with zipfile.ZipFile(dist_dir / "unihome.zip") as z:
        univ_natives = sorted(n for n in z.namelist() if n.startswith("_native/"))
        assert univ_natives == [
            "_native/darwin_arm64.abi3.so",
            "_native/linux_x86_64_musl.abi3.so",
        ]

    for zip_name, native_arc in (
        ("unihome-darwin-arm64.zip", "_native/darwin_arm64.abi3.so"),
        ("unihome-linux-x86_64-musl.zip", "_native/linux_x86_64_musl.abi3.so"),
    ):
        with zipfile.ZipFile(dist_dir / zip_name) as z:
            natives = [n for n in z.namelist() if n.startswith("_native/")]
            assert natives == [native_arc]
            info = z.getinfo(native_arc)
            assert (info.external_attr >> 16) == 0o755

    no_native = build.build(tag, tmp_path / "no-native.zip", native_tags=())
    with zipfile.ZipFile(no_native) as z:
        assert [n for n in z.namelist() if n.startswith("_native/")] == []

    with pytest.raises(FileNotFoundError):
        build.build(tag, tmp_path / "missing.zip", native_tags=("missing_arch",))

    # Slim Marketplace zip omits all _native binaries and adds PyPI wheel req, while split zips stay self-contained
    slim_dir = tmp_path / "slim_dist"
    wheel_req = f"unihome-core=={build.manifest_version()}"
    slim_outs = build.build_split_releases(tag, slim_dir, slim_universal=True, wheel_requirement=wheel_req)
    assert [p.name for p in slim_outs] == [
        "unihome.zip",
        "unihome-darwin-arm64.zip",
        "unihome-linux-x86_64-musl.zip",
    ]
    with zipfile.ZipFile(slim_dir / "unihome.zip") as z:
        assert [n for n in z.namelist() if n.startswith("_native/")] == []
        slim_manifest = json.loads(z.read("manifest.json"))
        assert wheel_req in slim_manifest["requirements"]
    with zipfile.ZipFile(slim_dir / "unihome-darwin-arm64.zip") as z:
        assert [n for n in z.namelist() if n.startswith("_native/")] == ["_native/darwin_arm64.abi3.so"]
        split_manifest = json.loads(z.read("manifest.json"))
        assert wheel_req not in split_manifest["requirements"]


def test_build_native_wheel_and_import_isolated(tmp_path):
    import base64
    import hashlib
    import os
    import subprocess

    wheel_mod = _load("build_native_wheel")
    so_path = ROOT / "custom_components" / "unihome" / "_native" / "darwin_arm64.abi3.so"
    if not so_path.is_file():
        pytest.skip("darwin_arm64.abi3.so not present")

    ver = json.loads(MANIFEST.read_text(encoding="utf-8"))["version"]
    whl_path = wheel_mod.build_wheel(so_path, "darwin_arm64", ver, tmp_path / "wheels")
    assert whl_path.name == f"unihome_core-{ver}-cp312-abi3-macosx_11_0_arm64.whl"

    site_dir = tmp_path / "site"
    with zipfile.ZipFile(whl_path) as zf:
        names = set(zf.namelist())
        assert "unihome_core.abi3.so" in names
        dist_info = f"unihome_core-{ver}.dist-info"
        assert f"{dist_info}/METADATA" in names
        assert f"{dist_info}/WHEEL" in names
        assert f"{dist_info}/RECORD" in names

        record_text = zf.read(f"{dist_info}/RECORD").decode("utf-8")
        for line in record_text.strip().splitlines():
            fname, digest, size = line.split(",")
            if fname == f"{dist_info}/RECORD":
                assert digest == "" and size == ""
                continue
            blob = zf.read(fname)
            expected = "sha256=" + base64.urlsafe_b64encode(hashlib.sha256(blob).digest()).rstrip(b"=").decode("ascii")
            assert digest == expected
            assert int(size) == len(blob)

        zf.extractall(site_dir)

    empty_native = tmp_path / "empty_native"
    empty_native.mkdir()
    code = (
        "import sys; "
        f"sys.path.insert(0, {str(ROOT)!r}); "
        f"sys.path.insert(0, {str(site_dir)!r}); "
        "from unihome.core import native; "
        "native.reset_native_cache(); "
        "m = native.get_native_core(); "
        "assert m.BACKEND == 'rust-native-abi3'; "
        "assert m.CatalogEngine().stats()['total_entries'] > 10000; "
        "assert m.BleMeshEngine(256).stats()['capacity'] >= 256; "
        "assert len(m.sm3_hex(b'abc')) == 64; "
    )
    env = dict(os.environ)
    env["UNIHOME_NATIVE_DIR"] = str(empty_native)
    proc = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True, env=env)
    assert proc.returncode == 0, proc.stderr + proc.stdout

