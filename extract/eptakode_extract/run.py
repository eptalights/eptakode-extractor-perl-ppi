"""Run ppi_to_json.pl over every selected Perl file (one process per file, so a hang or crash
only costs that file) and record one result per file."""

from __future__ import annotations

import os
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Dict, List, Optional, Tuple

from .util import append_jsonl, glob_match, read_jsonl, sha

WROTE = "writing to -- "
RESULT = "RESULT\t"          # RESULT\tstatus=ok\tissues=0\troundtrip=1\tencoding=utf-8\tnodes=123


def _has_perl_shebang(path: str) -> bool:
    try:
        with open(path, "rb") as f:
            head = f.read(256)
    except OSError:
        return False
    first = head.split(b"\n", 1)[0]
    return first.startswith(b"#!") and b"perl" in first


def collect_units(src: str, extensions: List[str], include: List[str], exclude: List[str],
                  max_bytes: int, scan_shebang: bool = True) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Returns (units to run, files skipped for size)."""
    units: List[Dict[str, Any]] = []
    big: List[Dict[str, Any]] = []
    exts = set(extensions)
    src = os.path.abspath(src)
    for dp, dn, fn in os.walk(src):
        rel_dir = os.path.relpath(dp, src)
        rel_dir = "" if rel_dir == "." else rel_dir
        dn[:] = sorted(d for d in dn if not (exclude and glob_match(os.path.join(rel_dir, d, "_"), exclude)))
        for f in sorted(fn):
            rel = os.path.join(rel_dir, f)
            full = os.path.join(dp, f)
            ext = os.path.splitext(f)[1]
            if not os.path.isfile(full):
                continue
            if ext not in exts:
                if ext or not scan_shebang or not _has_perl_shebang(full):
                    continue
            if include and not glob_match(rel, include):
                continue
            if exclude and glob_match(rel, exclude):
                continue
            try:
                size = os.path.getsize(full)
            except OSError:
                continue
            u = {"unit": rel, "id": sha(rel), "file": full, "size": size}
            (big if size > max_bytes else units).append(u)
    return units, big


def _parse_result(text: str) -> Dict[str, str]:
    for l in text.splitlines():
        if l.startswith(RESULT):
            return dict(kv.split("=", 1) for kv in l[len(RESULT):].split("\t") if "=" in kv)
    return {}


def run_unit(u: Dict[str, Any], script: str, data: str, timeout: int, pretty: bool = False,
             perl: str = "perl") -> Dict[str, Any]:
    out_path = os.path.join(data, u["unit"] + ".json")
    cmd = [perl, script, "--input", u["file"], "--output", out_path, "--label", u["unit"]]
    if not pretty:
        cmd.append("--nopretty")
    t0 = time.time()
    status, rc, out, err = "ok", 0, b"", b""
    try:
        p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout)
        rc, out, err = p.returncode, p.stdout, p.stderr
        if rc == 0:
            status = "ok"
        elif rc == 2:
            status = "parse_error"
        elif rc < 0 or rc >= 128:
            status = "crash"
        else:
            status = "failed"
    except subprocess.TimeoutExpired:
        status, rc = "timeout", 124
    except OSError as e:
        status, rc, err = "exec_failed", 127, str(e).encode()

    text = out.decode("utf-8", "replace")
    res = _parse_result(text)
    written = os.path.exists(out_path) and any(l.startswith(WROTE) for l in text.splitlines())
    rec: Dict[str, Any] = {
        "unit": u["unit"], "id": u["id"], "status": status, "rc": rc, "seconds": round(time.time() - t0, 2),
        "size": u["size"], "written": 1 if written else 0,
    }
    if res:
        rec["issues"] = int(res.get("issues", 0) or 0)
        rec["roundtrip"] = res.get("roundtrip") == "1"
        rec["encoding"] = res.get("encoding", "")
        rec["nodes"] = int(res.get("nodes", 0) or 0)
        if res.get("status") == "ok_with_issues" and status == "ok":
            rec["has_issues"] = True
    if status != "ok":
        rec["error"] = ((text + "\n" + err.decode("utf-8", "replace")).strip())[-1500:]
        if status != "parse_error" and os.path.exists(out_path) and not written:
            try:
                os.unlink(out_path)   # a half-written file from a killed process
            except OSError:
                pass
    return rec


def run_all(units: List[Dict[str, Any]], script: str, data: str, meta: str, jobs: int, timeout: int,
            pretty: bool = False, resume: bool = False, progress=None, perl: str = "perl") -> int:
    log_path = os.path.join(meta, "units.jsonl")
    done = set()
    if resume:
        # parse errors are deterministic; crashes and timeouts are worth another try
        done = {r["unit"] for r in read_jsonl(log_path) if r.get("status") in ("ok", "parse_error")}
    elif os.path.exists(log_path):
        os.unlink(log_path)
    todo = [u for u in units if u["unit"] not in done]

    def work(u):
        r = run_unit(u, script, data, timeout, pretty, perl)
        append_jsonl(log_path, r)
        return r

    with ThreadPoolExecutor(max_workers=max(1, jobs)) as ex:
        for i, _ in enumerate(ex.map(work, todo), 1):
            if progress and (i % 200 == 0 or i == len(todo)):
                progress(f"extracted {i}/{len(todo)} files")
    return len(todo)
