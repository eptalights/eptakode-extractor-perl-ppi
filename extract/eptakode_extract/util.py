"""Small helpers shared by the commands."""

from __future__ import annotations

import fnmatch
import hashlib
import json
import os
import sys
from typing import Any, Dict, List


def sha(*parts: str, n: int = 12) -> str:
    return hashlib.sha1("\0".join(parts).encode("utf-8", "replace")).hexdigest()[:n]


def log(msg: str) -> None:
    """Progress goes to stderr; stdout is kept for the final JSON verdict."""
    print(msg, file=sys.stderr, flush=True)


def tail(path: str, lines: int = 40) -> List[str]:
    try:
        with open(path, "r", errors="replace") as f:
            return [l.rstrip("\n") for l in f.readlines()[-lines:]]
    except OSError:
        return []


def write_json(path: str, obj: Any) -> None:
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(obj, f, indent=2)
        f.write("\n")
    os.replace(tmp, path)


def read_jsonl(path: str) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    try:
        with open(path, "r") as f:
            for line in f:
                line = line.strip()
                if line:
                    try:
                        out.append(json.loads(line))
                    except ValueError:
                        pass  # a torn last line from a killed run
    except OSError:
        pass
    return out


def append_jsonl(path: str, obj: Dict[str, Any]) -> None:
    """One write() per record on an O_APPEND file."""
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    data = (json.dumps(obj) + "\n").encode()
    fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
    try:
        os.write(fd, data)
    finally:
        os.close(fd)


def glob_match(path: str, pats: List[str]) -> bool:
    return any(fnmatch.fnmatchcase(path, p) or fnmatch.fnmatchcase("/" + path, p) for p in pats)
