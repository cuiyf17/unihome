# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'build_release_zip' == '__init__' else _il.import_module('.build_release_zip', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

def _compact_py_tokens(src: str, expected_dump: str, *, reindent: bool = False) -> str:
    """Drop redundant whitespace and optionally 1-space indent Python while verifying AST & warning equivalence."""
    lines = src.splitlines(keepends=True)
    offs = [0]
    for ln in lines:
        offs.append(offs[-1] + len(ln))
    toks = list(tokenize.generate_tokens(io.StringIO(src).readline))
    drop_comma_idx: set[int] = set()
    scan_fdepth = 0
    stack: list[list[int | str | bool]] = []
    for idx, t in enumerate(toks):
        tt = t.type
        if tt == _FSTRING_START:
            scan_fdepth += 1
            continue
        if tt == _FSTRING_END:
            scan_fdepth = max(0, scan_fdepth - 1)
            continue
        if scan_fdepth > 0 or tt != tokenize.OP:
            continue
        if t.string in "([{":
            prev_sig = None
            k = idx - 1
            while k >= 0:
                if toks[k].type not in (
                    tokenize.NL,
                    tokenize.NEWLINE,
                    tokenize.INDENT,
                    tokenize.DEDENT,
                    tokenize.ENCODING,
                ):
                    prev_sig = toks[k]
                    break
                k -= 1
            is_call_or_def = t.string == "(" and prev_sig is not None and (
                (prev_sig.type == tokenize.NAME and not keyword.iskeyword(prev_sig.string))
                or (prev_sig.type == tokenize.OP and prev_sig.string in (")", "]"))
            )
            stack.append([t.string, 0, is_call_or_def, -1])
        elif t.string == "," and stack:
            stack[-1][1] += 1
            stack[-1][3] = idx
        elif t.string in ")]}" and stack:
            kind, commas, is_call_or_def, last_comma = stack.pop()
            j = idx - 1
            while j >= 0 and toks[j].type in (tokenize.NL, tokenize.NEWLINE):
                j -= 1
            if j == last_comma and (kind in ("[", "{") or is_call_or_def or commas >= 2):
                drop_comma_idx.add(last_comma)
    out: list[str] = []
    depth = 0
    fdepth = 0
    prev: tokenize.TokenInfo | None = None
    at_sol = True
    for idx, t in enumerate(toks):
        if idx in drop_comma_idx:
            continue
        tt = t.type
        if tt in (tokenize.ENCODING, tokenize.ENDMARKER):
            continue
        if tt == tokenize.INDENT:
            depth += 1
            if not reindent:
                prev = t
            continue
        if tt == tokenize.DEDENT:
            depth = max(0, depth - 1)
            if not reindent:
                prev = t
            continue
        if tt in (tokenize.NEWLINE, tokenize.NL):
            out.append("\n")
            at_sol = True
            prev = t
            continue
        cur_start = offs[t.start[0] - 1] + t.start[1]
        cur_end = offs[t.end[0] - 1] + t.end[1]
        tok_txt = src[cur_start:cur_end] if tt == _FSTRING_MIDDLE else t.string
        if at_sol:
            if fdepth == 0:
                out.append(" " * depth if reindent else " " * t.start[1])
            elif prev is not None:
                prev_end = offs[prev.end[0] - 1] + prev.end[1]
                if cur_start > prev_end:
                    out.append(src[prev_end:cur_start])
            at_sol = False
        elif prev is not None and prev.type not in (
            tokenize.NEWLINE,
            tokenize.NL,
            tokenize.INDENT,
            tokenize.DEDENT,
        ):
            if fdepth > 0:
                prev_end = offs[prev.end[0] - 1] + prev.end[1]
                if cur_start > prev_end:
                    out.append(src[prev_end:cur_start])
            else:
                ps, cs = prev.string, tok_txt
                if prev.end[0] != t.start[0] or prev.end[1] < t.start[1]:
                    p_word = ps[-1].isalnum() or ps[-1] == "_"
                    c_word = bool(cs) and (cs[0].isalnum() or cs[0] == "_")
                    p_quote = ps[-1] in "\"'"
                    c_quote = bool(cs) and cs[0] in "\"'"
                    if (
                        (p_word and (c_word or c_quote))
                        or (p_quote and (c_word or c_quote))
                        or (prev.type == tokenize.NUMBER and (c_word or cs.startswith(".")))
                        or (ps == "." and tt == tokenize.NUMBER)
                        or (ps[-1] in "+-" and cs[:1] in "+-")
                        or (ps == "=" and cs[:1] == "=")
                        or (ps in ("!", "<", ">", "*", "/", "%", "&", "|", "^", "~") and cs[:1] == "=")
                    ):
                        out.append(" ")
        if tt == _FSTRING_START:
            fdepth += 1
        elif tt == _FSTRING_END:
            fdepth = max(0, fdepth - 1)
        out.append(tok_txt)
        prev = t
    cand = "".join(out)
    if not cand.endswith("\n"):
        cand += "\n"
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", SyntaxWarning)
            if ast.dump(ast.parse(cand)) == expected_dump:
                return cand
    except (SyntaxError, Warning):
        pass
    return src
def _apply_cuts(src: str, cuts: list[tuple[int, int, str]]) -> str:
    buf: list[str] = []
    prev = 0
    for s, e, repl in sorted(cuts):
        if s > prev:
            buf.append(src[prev:s])
        if s >= prev:
            if repl:
                buf.append(repl)
            prev = e
    buf.append(src[prev:])
    return "".join(buf)
def _prune_unused_type_imports(src: str) -> str:
    """Drop top-level ``typing`` / ``collections.abc`` / ``types`` / ``__future__`` imports left unused after stripping annotations."""
    if "load_split_part" in src:
        return src
    try:
        tree = ast.parse(src)
    except SyntaxError:
        return src
    exported: set[str] = set()
    for n in ast.walk(tree):
        if (
            isinstance(n, ast.Assign)
            and any(isinstance(t, ast.Name) and t.id == "__all__" for t in n.targets)
        ) or (
            isinstance(n, ast.AnnAssign)
            and isinstance(n.target, ast.Name)
            and n.target.id == "__all__"
        ):
            val = n.value
            if (
                isinstance(val, (ast.List, ast.Tuple, ast.Set))
                and all(isinstance(e, ast.Constant) and isinstance(e.value, str) for e in val.elts)
            ):
                exported.update(e.value for e in val.elts)  # type: ignore[misc]
            else:
                return src
        elif isinstance(n, ast.AugAssign) and isinstance(n.target, ast.Name) and n.target.id == "__all__":
            return src
    loaded = {
        n.id for n in ast.walk(tree)
        if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load)
    } | exported
    has_any_ann = any(
        (isinstance(n, ast.arg) and n.annotation is not None)
        or (isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.returns is not None)
        or isinstance(n, ast.AnnAssign)
        for n in ast.walk(tree)
    )
    lines = src.splitlines(keepends=True)
    changed = False
    repl_lines: dict[int, str] = {}
    drop_set: set[int] = set()
    for stmt in tree.body:
        if (
            isinstance(stmt, ast.ImportFrom)
            and stmt.level == 0
            and stmt.module in ("typing", "collections.abc", "types", "__future__")
            and stmt.end_lineno is not None
        ):
            if stmt.module == "__future__":
                if not has_any_ann and len(stmt.names) == 1 and stmt.names[0].name == "annotations":
                    drop_set.update(range(stmt.lineno, stmt.end_lineno + 1))
                    changed = True
                continue
            if any(a.name == "*" for a in stmt.names):
                continue
            kept = [a for a in stmt.names if (a.asname or a.name) in loaded]
            if len(kept) == len(stmt.names):
                continue
            changed = True
            if not kept:
                drop_set.update(range(stmt.lineno, stmt.end_lineno + 1))
            else:
                parts = [f"{a.name} as {a.asname}" if a.asname else a.name for a in kept]
                if stmt.end_lineno > stmt.lineno:
                    drop_set.update(range(stmt.lineno + 1, stmt.end_lineno + 1))
                repl_lines[stmt.lineno] = f"from {stmt.module} import {','.join(parts)}\n"
    if not changed:
        return src
    cand = "".join(
        repl_lines[idx] if idx in repl_lines else ln
        for idx, ln in enumerate(lines, 1)
        if idx in repl_lines or idx not in drop_set
    ) or "\n"
    try:
        ast.parse(cand)
        return cand
    except SyntaxError:
        return src
def strip_python(src: str, *, prune_imports: bool = True) -> str:
    """Strip comments, standalone docstrings, type-only blocks, deferred annotations, and excess indentation."""
    tree = ast.parse(src)
    has_future_annotations = any(
        isinstance(n, ast.ImportFrom)
        and n.module == "__future__"
        and any(a.name == "annotations" for a in n.names)
        for n in tree.body
    )
    lines = src.splitlines(keepends=True)
    offs = [0]
    for ln in lines:
        offs.append(offs[-1] + len(ln))

    cuts: list[tuple[int, int, str]] = []
    doc_nodes: dict[tuple[int, int, int, int], str] = {}
    stripped_tc_nodes: set[int] = set()
    for node in ast.walk(tree):
        if (
            isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
            and node.body
            and isinstance(node.body[0], ast.Expr)
        ):
            val = node.body[0].value
            if isinstance(val, ast.Constant) and isinstance(val.value, str):
                sc = _ast_col_char(lines, offs, node.body[0].lineno, node.body[0].col_offset) - offs[node.body[0].lineno - 1]
                ec = _ast_col_char(lines, offs, node.body[0].end_lineno, node.body[0].end_col_offset) - offs[node.body[0].end_lineno - 1]
                repl = "pass" if len(node.body) == 1 and not isinstance(node, ast.Module) else ""
                doc_nodes[(node.body[0].lineno, sc, node.body[0].end_lineno, ec)] = repl
        if (
            has_future_annotations
            and isinstance(node, ast.If)
            and not node.orelse
            and isinstance(node.test, ast.Name)
            and node.test.id == "TYPE_CHECKING"
            and node.end_lineno is not None
            and node.end_col_offset is not None
        ):
            cuts.append((
                _ast_col_char(lines, offs, node.lineno, node.col_offset),
                _ast_col_char(lines, offs, node.end_lineno, node.end_col_offset),
                "",
            ))
            for sub in ast.walk(node):
                stripped_tc_nodes.add(id(sub))

    if stripped_tc_nodes:
        # Remove `from typing import TYPE_CHECKING` only if no other reference exists outside stripped blocks.
        other_tc_refs = any(
            isinstance(n, ast.Name) and n.id == "TYPE_CHECKING" and id(n) not in stripped_tc_nodes
            for n in ast.walk(tree)
        )
        if not other_tc_refs:
            for node in tree.body:
                if (
                    isinstance(node, ast.ImportFrom)
                    and node.module == "typing"
                    and len(node.names) == 1
                    and node.names[0].name == "TYPE_CHECKING"
                    and node.names[0].asname is None
                    and node.end_lineno is not None
                    and node.end_col_offset is not None
                ):
                    cuts.append((
                        _ast_col_char(lines, offs, node.lineno, node.col_offset),
                        _ast_col_char(lines, offs, node.end_lineno, node.end_col_offset),
                        "",
                    ))

    tokens = list(tokenize.generate_tokens(io.StringIO(src).readline))
    for tok in tokens:
        if tok.type == tokenize.COMMENT:
            if tok.start[0] <= 2 and "coding" in tok.string:
                continue
            cuts.append((offs[tok.start[0] - 1] + tok.start[1], offs[tok.end[0] - 1] + tok.end[1], ""))
        elif tok.type == tokenize.STRING and (
            doc_repl := doc_nodes.get((tok.start[0], tok.start[1], tok.end[0], tok.end[1]))
        ) is not None:
            cuts.append((offs[tok.start[0] - 1] + tok.start[1], offs[tok.end[0] - 1] + tok.end[1], doc_repl))

    ann_cuts = _strip_fn_annotations(tree, lines, offs, tokens) if has_future_annotations else []
    cleaned = _apply_cuts(src, cuts + ann_cuts) if ann_cuts else _apply_cuts(src, cuts)
    try:
        ast.parse(cleaned)
    except SyntaxError:
        if not ann_cuts:
            return src
        cleaned = _apply_cuts(src, cuts)
        try:
            ast.parse(cleaned)
        except SyntaxError:
            return src
    if prune_imports:
        cleaned = _prune_unused_type_imports(cleaned)
    str_lines: set[int] = set()
    for tok in tokenize.generate_tokens(io.StringIO(cleaned).readline):
        if tok.type in (tokenize.STRING, _FSTRING_MIDDLE) and tok.start[0] != tok.end[0]:
            str_lines.update(range(tok.start[0], tok.end[0] + 1))
    out_lines: list[str] = []
    for idx, ln in enumerate(cleaned.splitlines(), 1):
        if idx in str_lines:
            out_lines.append(ln)
        else:
            s = ln.rstrip()
            if s:
                out_lines.append(s)
    res = "\n".join(out_lines) + "\n"
    res_tree = ast.parse(res)
    res_dump = ast.dump(res_tree)
    res_str_lines: set[int] = set()
    first_tok_depth: dict[int, int] = {}
    depth = 0
    for tok in tokenize.generate_tokens(io.StringIO(res).readline):
        if tok.type in (tokenize.STRING, _FSTRING_MIDDLE) and tok.start[0] != tok.end[0]:
            res_str_lines.update(range(tok.start[0], tok.end[0] + 1))
        if tok.type not in (tokenize.NL, tokenize.NEWLINE, tokenize.ENCODING, tokenize.ENDMARKER):
            first_tok_depth.setdefault(tok.start[0], depth)
            if tok.type == tokenize.OP:
                if tok.string in "([{":
                    depth += 1
                elif tok.string in ")]}":
                    depth = max(0, depth - 1)
    res_lines = [
        ln if idx in res_str_lines or first_tok_depth.get(idx, 0) == 0 else ln.lstrip(" ")
        for idx, ln in enumerate(res.splitlines(), 1)
    ]
    merged_lines: list[str] = []
    for idx, ln in enumerate(res_lines, 1):
        if (
            merged_lines
            and idx not in res_str_lines
            and (idx - 1) not in res_str_lines
            and first_tok_depth.get(idx, 0) > 0
            and not merged_lines[-1].endswith("\\")
        ):
            prev = merged_lines[-1]
            cur = ln.lstrip(" ")
            sep = "" if (not prev or prev[-1] in "([{" or cur.startswith((")", "]", "}", ",", ":", "."))) else " "
            merged_lines[-1] = prev + sep + cur
        else:
            merged_lines.append(ln)
    if merged_lines != res_lines:
        candidate_joined = "\n".join(merged_lines) + "\n"
        try:
            if ast.dump(ast.parse(candidate_joined)) == res_dump:
                res_lines = merged_lines
        except SyntaxError:
            pass
    indents = [
        len(ln) - len(ln.lstrip(" "))
        for idx, ln in enumerate(res_lines, 1)
        if idx not in res_str_lines and ln and not ln.startswith("\t")
    ]
    for div in (4, 2, 1):
        if div > 1 and not (indents and all(n % div == 0 for n in indents)):
            continue
        compact = "\n".join(
            ln
            if idx in res_str_lines
            else (" " * ((len(ln) - len(ln.lstrip(" "))) // div) + ln.lstrip(" "))
            for idx, ln in enumerate(res_lines, 1)
        ) + "\n"
        try:
            if ast.dump(ast.parse(compact)) == res_dump:
                return _compact_py_tokens(compact, res_dump, reindent=True)
        except SyntaxError:
            pass
    return _compact_py_tokens(res, res_dump, reindent=True)
def manifest_version() -> str:
    return json.loads((INTEGRATION / "manifest.json").read_text(encoding="utf-8"))["version"]
def stamped_manifest(tag: str, *, extra_requirements: tuple[str, ...] = ()) -> str:
    manifest = json.loads((INTEGRATION / "manifest.json").read_text(encoding="utf-8"))
    if tag != f"v{manifest['version']}":
        raise SystemExit(f"tag {tag} does not match manifest version v{manifest['version']}")
    reqs = list(manifest.get("requirements", []))
    for dep in (*CORE_REQUIREMENTS, *extra_requirements):
        if dep and dep not in reqs:
            reqs.append(dep)
    manifest["requirements"] = reqs
    return json.dumps(manifest, ensure_ascii=False, separators=(",", ":"))
def _collect(
    base: Path,
    prefix: str = "",
    *,
    skip_names: set[str] | None = None,
    skip_top_dirs: set[str] | None = None,
    skip_rels: set[str] | None = None,
) -> list[tuple[Path, str]]:
    bad_names = _SKIP_NAMES if skip_names is None else skip_names
    out: list[tuple[Path, str]] = []
    for p in sorted(base.rglob("*")):
        rel = p.relative_to(base)
        rel_posix = rel.as_posix()
        if not p.is_file() or _SKIP_DIRS & set(rel.parts):
            continue
        if skip_top_dirs and rel.parts[0] in skip_top_dirs:
            continue
        if skip_rels and rel_posix in skip_rels:
            continue
        if p.suffix in _SKIP_SUFFIXES or p.name in bad_names:
            continue
        arcname = f"{prefix}/{rel_posix}" if prefix else rel_posix
        out.append((p, arcname))
    return out
def _migrate_offline_deferred() -> bool:
    """Only skip cli/migrate_offline.py when cli/migrate_cmd.py does not import it at module top level."""
    cmd_py = CORE_PKG / "cli" / "migrate_cmd.py"
    if not cmd_py.is_file():
        return False
    tree = ast.parse(cmd_py.read_text(encoding="utf-8"))
    return not any(
        isinstance(n, ast.ImportFrom) and n.module == "migrate_offline"
        for n in tree.body
    )
def _is_native_binary_arcname(arcname: str) -> bool:
    return arcname.startswith("_native/") and arcname.endswith((".so", ".pyd"))
def _native_tag_from_filename(filename: str) -> str:
    for suffix in (".abi3.so", ".abi3.pyd", ".so", ".pyd"):
        if filename.endswith(suffix):
            return filename[: -len(suffix)]
    return Path(filename).stem
def split_zip_filename(native_tag: str) -> str:
    """Return the split release zip filename for a native arch tag."""
    slug = native_tag.replace("x86_64", "x86\x0064").replace("_", "-").replace("\x00", "_")
    return f"unihome-{slug}.zip"
def available_native_tags(integration_dir: Path | None = None) -> tuple[str, ...]:
    """Return sorted native binary tags currently staged under `_native/`."""
    native_dir = (integration_dir or INTEGRATION) / "_native"
    if not native_dir.is_dir():
        return ()
    return tuple(
        sorted(
            _native_tag_from_filename(p.name)
            for p in native_dir.iterdir()
            if p.is_file() and p.name.endswith((".so", ".pyd"))
        )
    )
def _entries(native_tags: tuple[str, ...] | None = None) -> list[tuple[Path, str]]:
    skip_core_rels = set(_SKIP_CORE_RELS)
    if _migrate_offline_deferred():
        skip_core_rels.add("cli/migrate_offline.py")
    entries = _collect(INTEGRATION) + _collect(
        CORE_PKG,
        "_lib/unihome",
        skip_names=_SKIP_CORE_NAMES,
        skip_top_dirs=_SKIP_CORE_TOP_DIRS,
        skip_rels=skip_core_rels,
    )
    if native_tags is not None:
        wanted = set(native_tags)
        present = set(available_native_tags(INTEGRATION))
        missing = sorted(wanted - present)
        if missing:
            raise FileNotFoundError(
                f"missing requested native binary for tag(s): {', '.join(missing)}"
            )
        entries = [
            (p, arcname)
            for p, arcname in entries
            if not _is_native_binary_arcname(arcname)
            or _native_tag_from_filename(arcname.rsplit("/", 1)[-1]) in wanted
        ]
    for src, arcname in _LEGAL_FILES:
        if not src.is_file():
            raise FileNotFoundError(f"required legal file missing: {src}")
        entries.append((src, arcname))
    return entries
def files(native_tags: tuple[str, ...] | None = None) -> list[Path]:
    return [p for p, _ in _entries(native_tags=native_tags)]
def _minify_svg(src: str) -> str:
    src = re.sub(r"<!--.*?-->", "", src, flags=re.S)
    src = re.sub(r">\s+<", "><", src)
    return re.sub(r"\s+", " ", src).strip() + "\n"
_TRANSFORM_CACHE: dict[tuple[str, int, int, tuple[tuple[str, ...], tuple[str, ...]]], tuple[str, bytes, int]] = {}
def _transform_entry(
    p: Path,
    name: str,
    manifest_text: str,
    locale_keys: tuple[tuple[str, ...], tuple[str, ...]] = ((), ()),
) -> tuple[str, bytes, int]:
    if name == "manifest.json":
        return name, manifest_text.encode("utf-8"), zipfile.ZIP_DEFLATED
    st = p.stat()
    cacheable = not name.endswith((".so", ".pyd"))
    ckey = (name, st.st_mtime_ns, st.st_size, locale_keys)
    if cacheable and (cached := _TRANSFORM_CACHE.get(ckey)) is not None:
        return cached
    data = p.read_bytes()
    if name in _GZ_CONVERT_JSON:
        compact = json.dumps(json.loads(data), ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        gz = bytearray(gzip.compress(compact, compresslevel=9, mtime=0))
        gz[9] = 0xFF
        res = (f"{name}.gz", bytes(gz), zipfile.ZIP_STORED)
        if cacheable:
            _TRANSFORM_CACHE[ckey] = res
        return res
    if name.endswith((".gz", ".png")):
        return name, data, zipfile.ZIP_STORED
    if name.endswith(".svg"):
        return name, _minify_svg(data.decode("utf-8")).encode("utf-8"), zipfile.ZIP_DEFLATED
    if name.endswith(".json"):
        compact = json.dumps(json.loads(data), ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        return name, compact, zipfile.ZIP_DEFLATED
    if name.endswith(".js") and name.startswith("frontend/"):
        text = data.decode("utf-8")
        fname = name.rsplit("/", 1)[-1]
        keys = (
            locale_keys[0]
            if fname.startswith("i18n-")
            else locale_keys[1]
            if fname.startswith("ai-i18n-")
            else ()
        )
        if keys and (packed := pack_locale_module(text, keys)) is not None:
            res = (name, packed.encode("utf-8"), zipfile.ZIP_DEFLATED)
        else:
            res = (name, minify_js(text).encode("utf-8"), zipfile.ZIP_DEFLATED)
        if cacheable:
            _TRANSFORM_CACHE[ckey] = res
        return res
    if name.endswith(".py"):
        py_src = data.decode("utf-8")
        res = (name, strip_python(py_src, prune_imports=("compile(" not in py_src)).encode("utf-8"), zipfile.ZIP_DEFLATED)
        if cacheable:
            _TRANSFORM_CACHE[ckey] = res
        return res
    res = (name, data, zipfile.ZIP_DEFLATED)
    if cacheable:
        _TRANSFORM_CACHE[ckey] = res
    return res
def _write_zip_from_transformed(out: Path, items: list[tuple[str, bytes, int]]) -> Path:
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp_out = out.with_suffix(f"{out.suffix}.tmp")
    try:
        with zipfile.ZipFile(tmp_out, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
            for arcname, data, ctype in items:
                info = zipfile.ZipInfo(arcname, _FIXED_TIME)
                info.compress_type = ctype
                info.external_attr = (0o755 if arcname.endswith((".so", ".pyd")) else 0o644) << 16
                if ctype == zipfile.ZIP_DEFLATED:
                    z.writestr(info, data, compresslevel=9)
                else:
                    z.writestr(info, data)
        tmp_out.replace(out)
    except BaseException:
        if tmp_out.exists():
            tmp_out.unlink()
        raise
    return out
