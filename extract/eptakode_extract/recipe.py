"""Recipe (eptakode-extract.toml) loading with defaults. Uses tomllib when available
(Python 3.11+), otherwise a small built-in parser covering the subset recipes use."""

from __future__ import annotations

import ast
import copy
import os
import re
from typing import Any, Dict

DEFAULTS: Dict[str, Any] = {
    "project": {"name": ""},
    "extract": {
        "extensions": [".pl", ".pm", ".t", ".psgi", ".cgi"],
        "scan_shebang": True,          # also take extension-less files whose first line is #!...perl (bin/, cgi-bin/)
        "include": [],                 # glob filters on the path relative to the project; empty = all
        "exclude": ["**/.git/**", "**/blib/**", "**/local/**", "**/node_modules/**", "**/t/**", "**/xt/**",
                    "**/_build/**", "**/.build/**", "**/cover_db/**"],
        "jobs": 0,                     # 0 = all cores
        "timeout_per_file": 120,       # PPI can be very slow on pathological files; they are reported as timeouts
        "max_file_mb": 5,              # skip generated monsters; they are listed in the verdict
        "max_failed_fraction": 0.02,   # tolerated share of files that cannot be parsed or crash
        "pretty": False,               # pretty-printed JSON is several times larger
    },
}


def _merge(base: Dict[str, Any], over: Dict[str, Any]) -> Dict[str, Any]:
    out = copy.deepcopy(base)
    for k, v in over.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


def _mini_toml(text: str) -> Dict[str, Any]:
    root: Dict[str, Any] = {}
    cur = root
    lines = text.splitlines()
    i = 0
    while i < len(lines):
        line = lines[i].strip()
        i += 1
        if not line or line.startswith("#"):
            continue
        m = re.match(r"^\[([\w.\-]+)\]$", line)
        if m:
            cur = root
            for part in m.group(1).split("."):
                cur = cur.setdefault(part, {})
            continue
        if "=" not in line:
            raise ValueError(f"bad recipe line: {line!r}")
        key, _, val = line.partition("=")
        key, val = key.strip().strip('"'), val.strip()
        while val.count("[") > val.count("]"):  # multi-line array
            val += " " + re.sub(r"\s#.*$", "", lines[i].strip())
            i += 1
        val = re.sub(r"\s#[^\"']*$", "", val)
        val = val.replace("true", "True").replace("false", "False")
        cur[key] = ast.literal_eval(val)
    return root


def parse(text: str) -> Dict[str, Any]:
    try:
        import tomllib  # type: ignore
        return tomllib.loads(text)
    except ImportError:
        pass
    try:
        import tomli  # type: ignore
        return tomli.loads(text)
    except ImportError:
        return _mini_toml(text)


def load(path: str | None) -> Dict[str, Any]:
    data: Dict[str, Any] = {}
    if path and os.path.exists(path):
        with open(path, "r") as f:
            data = parse(f.read())
    r = _merge(DEFAULTS, data)
    if not r["extract"]["jobs"]:
        r["extract"]["jobs"] = os.cpu_count() or 2
    r["extract"]["extensions"] = [e if e.startswith(".") else "." + e for e in r["extract"]["extensions"]]
    return r


def dump_toml(r: Dict[str, Any]) -> str:
    def s(v: Any) -> str:
        if isinstance(v, bool):
            return "true" if v else "false"
        if isinstance(v, (int, float)):
            return str(v)
        if isinstance(v, list):
            return "[" + ", ".join(s(x) for x in v) + "]"
        return '"' + str(v).replace("\\", "\\\\").replace('"', '\\"') + '"'
    out = []
    for sec, vals in r.items():
        out.append(f"[{sec}]")
        for k, v in vals.items():
            out.append(f"{k} = {s(v)}")
        out.append("")
    return "\n".join(out)
