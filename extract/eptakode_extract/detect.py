"""Look at a Perl project and propose a starting recipe."""

from __future__ import annotations

import copy
import os
import re
from typing import Any, Dict, List

from . import recipe as recipe_mod
from .run import _has_perl_shebang

FRAMEWORKS = (("Mojolicious", "mojolicious"), ("Catalyst", "catalyst"), ("Dancer2", "dancer2"), ("Dancer", "dancer"),
              ("Plack", "plack"), ("Moose", "moose"), ("Moo", "moo"), ("Dist::Zilla", "dist-zilla"))


def _read(path: str, limit: int = 200_000) -> str:
    try:
        with open(path, "r", errors="replace") as f:
            return f.read(limit)
    except OSError:
        return ""


def detect(src: str) -> Dict[str, Any]:
    notes: List[str] = []
    layout = "plain"
    marks = [(n, os.path.exists(os.path.join(src, n))) for n in
             ("cpanfile", "Makefile.PL", "Build.PL", "dist.ini", "META.json", "META.yml", "app.psgi")]
    present = [n for n, ok in marks if ok]
    if "dist.ini" in present:
        layout = "dist-zilla"
    elif "Makefile.PL" in present or "Build.PL" in present:
        layout = "cpan-dist"
    elif "app.psgi" in present:
        layout = "psgi-app"
    elif "cpanfile" in present:
        layout = "cpanfile-app"

    deptext = " ".join(_read(os.path.join(src, n)) for n in ("cpanfile", "Makefile.PL", "Build.PL", "dist.ini"))
    frameworks = [name for needle, name in FRAMEWORKS if re.search(r"\b" + re.escape(needle) + r"\b", deptext)]

    exts = set(recipe_mod.DEFAULTS["extract"]["extensions"])
    counts = {"perl": 0, "scripts_no_ext": 0, "tests": 0, "local_or_blib": 0}
    biggest = 0
    for dp, dn, fn in os.walk(src):
        rel = os.path.relpath(dp, src)
        top = rel.split(os.sep)[0]
        dn[:] = [d for d in dn if d not in (".git", "node_modules")]
        for f in fn:
            ext = os.path.splitext(f)[1]
            full = os.path.join(dp, f)
            is_perl = ext in exts
            if not is_perl and not ext and _has_perl_shebang(full):
                is_perl = True
                counts["scripts_no_ext"] += 1
            if not is_perl:
                continue
            if top in ("t", "xt"):
                counts["tests"] += 1
            elif top in ("local", "blib", "extlib"):
                counts["local_or_blib"] += 1
            else:
                counts["perl"] += 1
                try:
                    biggest = max(biggest, os.path.getsize(full))
                except OSError:
                    pass
        if sum(counts.values()) > 500000:
            break

    if counts["perl"] == 0:
        notes.append("no Perl files found outside t/, xt/, local/ and blib/; check the project path")
    if counts["tests"]:
        notes.append(f"{counts['tests']} file(s) under t/ and xt/ are excluded by default; "
                     "remove '**/t/**' from extract.exclude to extract the tests too")
    if counts["local_or_blib"]:
        notes.append(f"{counts['local_or_blib']} file(s) under local/, blib/ or extlib/ (installed dependencies, build output) "
                     "are excluded by default")
    if counts["scripts_no_ext"]:
        notes.append(f"{counts['scripts_no_ext']} extension-less script(s) with a perl shebang are included "
                     "(extract.scan_shebang = false turns that off)")
    if counts["perl"] > 20000:
        notes.append("large project: consider extract.include to limit the extraction to the directories you care about")
    if biggest > 5 * 1024 * 1024:
        notes.append("some files are larger than extract.max_file_mb and will be skipped (listed in the verdict)")
    notes.append("no Perl installation or `cpanm` run is needed for the project: PPI parses the source without running it "
                 "(it never executes `use`/`BEGIN`), so missing CPAN dependencies do not matter")

    r = copy.deepcopy(recipe_mod.DEFAULTS)
    r["project"]["name"] = os.path.basename(os.path.abspath(src).rstrip("/")) or "project"
    return {"layout": layout, "markers": present, "frameworks": frameworks, "perl_files": counts["perl"],
            "counts": counts, "notes": notes, "recipe": r}
