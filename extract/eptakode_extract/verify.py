"""Check that extraction really happened: per-file results vs. files on disk, plus a decode
sample. Writes _eptakode/manifest.json and returns the verdict dict."""

from __future__ import annotations

import json
import os
import random
import time
from typing import Any, Dict, List

from . import SCHEMA_MANIFEST, __version__
from .util import read_jsonl, write_json

EXIT = {"pass": 0, "needs_attention": 2, "fail": 3}


def _data_files(data_dir: str) -> List[str]:
    out = []
    for dp, _, fn in os.walk(data_dir):
        out += [os.path.join(dp, f) for f in fn if f.endswith(".json")]
    return out


def _decode(path: str) -> str:
    """'' if the file is a valid PPI dump, else a reason."""
    try:
        with open(path, "rb") as f:
            obj = json.loads(f.read().decode("utf-8"))
    except Exception as e:  # noqa: BLE001
        return f"{type(e).__name__}: {e}"
    if not isinstance(obj, dict):
        return "top level is not an object"
    if obj.get("status") == "error":
        return ""  # a parse failure is reported through units.jsonl, the file itself is well-formed
    doc = obj.get("document")
    if not isinstance(doc, dict) or doc.get("class") != "PPI::Document" or not isinstance(doc.get("children"), list):
        return "no PPI::Document tree"
    return ""


def verify(pack: str, ppi_version: str = "", max_failed_fraction: float = 0.02, sample: int = 30,
           skipped_large: List[Dict[str, Any]] | None = None, project: str = "",
           extra: Dict[str, Any] | None = None) -> Dict[str, Any]:
    meta = os.path.join(pack, "_eptakode")
    data_dir = os.path.join(pack, "data")
    units: Dict[str, Dict[str, Any]] = {}
    for r in read_jsonl(os.path.join(meta, "units.jsonl")):
        units[r["unit"]] = r  # last record wins (resume)
    skipped_large = skipped_large or []
    problems: List[str] = []
    warnings: List[str] = []
    next_: List[str] = []

    total = len(units)
    ok = [u for u, r in units.items() if r["status"] == "ok"]
    parse_err = [u for u, r in units.items() if r["status"] == "parse_error"]
    broken = [u for u, r in units.items() if r["status"] in ("crash", "timeout", "failed", "exec_failed")]
    with_issues = [u for u in ok if units[u].get("has_issues")]
    not_lossless = [u for u in ok if units[u].get("roundtrip") is False]
    latin1 = [u for u in ok if units[u].get("encoding") == "latin1"]
    empty_tree = [u for u in ok if units[u].get("nodes", 1) <= 1]
    written = sum(r.get("written", 0) for r in units.values())
    files = _data_files(data_dir)
    status = "pass"

    def raise_to(level: str) -> None:
        nonlocal status
        order = {"pass": 0, "needs_attention": 1, "fail": 2}
        if order[level] > order[status]:
            status = level

    if total == 0:
        raise_to("fail")
        problems.append("no Perl files were selected or run")
        next_.append("check the project path, extract.include/exclude and extract.extensions in the recipe; "
                     "by default t/, xt/, local/ and blib/ are excluded")
    elif not ok:
        raise_to("fail")
        problems.append("no file was parsed successfully")
    elif written == 0 or not files:
        raise_to("fail")
        problems.append("the extractor reported success but wrote no JSON files")
        next_.append("check that /out is writable by the container user and that there is free disk space")

    if parse_err:
        frac = len(parse_err) / max(1, total)
        msg = f"{len(parse_err)} of {total} file(s) could not be parsed ({frac:.1%})"
        if frac > max_failed_fraction:
            raise_to("needs_attention")
            problems.append(msg)
        else:
            warnings.append(msg + ", within the tolerated fraction")
        err = next((units[u].get("error", "") for u in parse_err if units[u].get("error")), "")
        next_.append(f"files that failed to parse, e.g. {parse_err[:5]}; if they are templates or fixtures, add them to extract.exclude")
        if err:
            next_.append("first error: " + err.strip().splitlines()[-1][:200])
    if broken:
        raise_to("needs_attention")
        kinds = sorted({units[u]["status"] for u in broken})
        problems.append(f"{len(broken)} file(s) crashed or timed out ({', '.join(kinds)}): e.g. {broken[:5]}")
        next_.append("raise extract.timeout_per_file (PPI is slow on very long lines and deep nesting) or exclude the files "
                     "via extract.exclude; see _eptakode/units.jsonl for the error text")
    if empty_tree:
        raise_to("needs_attention")
        problems.append(f"{len(empty_tree)} file(s) parsed to an empty tree: e.g. {empty_tree[:5]}")
    if files and len(files) > written:
        raise_to("needs_attention")
        problems.append(f"{len(files) - written} file(s) in data/ are not accounted for by this run (stale data from an earlier run?)")
        next_.append("rerun without --resume to start from an empty data/ folder")
    if with_issues:
        warnings.append(f"{len(with_issues)} file(s) parsed with issues (unknown tokens or unmatched braces, listed in each file's "
                        f"\"issues\"): e.g. {with_issues[:3]}")
    if not_lossless:
        warnings.append(f"{len(not_lossless)} file(s) do not round-trip (the tree does not serialise back to the source): "
                        f"e.g. {not_lossless[:3]}")
    if latin1:
        warnings.append(f"{len(latin1)} file(s) are not valid UTF-8 and were read as Latin-1 (\"encoding\": \"latin1\")")
    if skipped_large:
        warnings.append(f"{len(skipped_large)} file(s) skipped for size (extract.max_file_mb): e.g. "
                        f"{[s['unit'] for s in skipped_large[:3]]}")

    bad: List[Dict[str, str]] = []
    rnd = random.Random(0)
    checked = min(sample, len(files))
    for p in rnd.sample(files, checked):
        why = _decode(p)
        if why:
            bad.append({"file": os.path.relpath(p, pack), "why": why})
    if bad:
        raise_to("fail")
        problems.append(f"{len(bad)} of {checked} sampled files are not valid PPI dumps: {bad[:3]}")
        next_.append("the output is damaged; check disk space")

    manifest = {
        "schema": SCHEMA_MANIFEST, "tool_version": __version__,
        "created": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "project": project,
        "ppi_version": ppi_version, "status": status,
        "files": {"total": total, "ok": len(ok), "parse_error": len(parse_err), "crashed_or_timeout": len(broken),
                  "with_issues": len(with_issues), "not_lossless": len(not_lossless), "latin1": len(latin1),
                  "skipped_large": len(skipped_large)},
        "files_written": written, "files_on_disk": len(files), "decode_sample": {"checked": checked, "bad": bad},
        "problems": problems, "warnings": warnings,
    }
    if extra:
        manifest.update(extra)
    write_json(os.path.join(meta, "manifest.json"), manifest)
    return {"status": status, "exit_code": EXIT[status], "pack": pack, "ppi_version": ppi_version,
            "files": manifest["files"], "files_written": written, "files_on_disk": len(files),
            "problems": problems, "warnings": warnings, "next": next_[:8]}
