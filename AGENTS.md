# Extracting a Perl project with Eptakode (for coding agents)

Goal: turn a Perl project into an **extract pack** (the full PPI parse tree of every file as JSON,
one `.json` per source file) that the Eptakode engine can lift. Everything runs in Docker; the host
needs only `docker`. There is no build step and no dependency install: PPI parses the source without
running it (`use`, `BEGIN` and `require` are never executed), so `cpanm --installdeps` is not needed.

## The two arguments

| Variable  | Meaning | Example |
|-----------|---------|---------|
| `PROJECT` | The Perl project to extract (its source root). Mounted **read-only**, never modified. | `PROJECT=~/code/myapp` |
| `PACK`    | Where results go. Created if missing. Holds the recipe, `data/` and `_eptakode/`. One folder per project. | `PACK=~/packs/myapp` |

Extra flags go in `ARGS`, for example `ARGS=--resume`.

## Commands

```
make extract-image                               # once: Perl + PPI + the CLI (PERL_VERSION=5.40 by default)
make extract-detect PROJECT=<dir> PACK=<out>     # layout (CPAN dist, PSGI app, ...), frameworks, file counts; changes nothing
make extract-init   PROJECT=<dir> PACK=<out>     # write <out>/eptakode-extract.toml
make extract-run    PROJECT=<dir> PACK=<out>     # extract + verify
make extract-verify PROJECT=<dir> PACK=<out>     # re-check an existing pack
```

A command before `extract-image` prints `image ... not built` and a JSON verdict with exit code 4.
Progress goes to stderr. **The last line of stdout is a JSON verdict**: read only that.

## Loop

1. `extract-image`, then `extract-init`.
2. Open `<out>/eptakode-extract.toml`; set `include`/`exclude` if the user wants part of the project.
3. `extract-run`. Parse the last stdout line.
4. `exit_code` 0 → done: the pack is `<out>/data` plus `<out>/_eptakode/manifest.json`. `warnings[]` are
   worth passing on but need no action. 2 → needs attention, 3 → failed, 4 → bad usage/recipe. Follow
   `next[]`, edit the recipe, rerun. `ARGS=--resume` skips files already done (parse errors are not
   retried; crashes and timeouts are).
5. Stop and report after ~5 failed iterations with the verdict.

## Recipe (`eptakode-extract.toml`)

```toml
[project]
name = "myapp"
[extract]
extensions = [".pl", ".pm", ".t", ".psgi", ".cgi"]
scan_shebang = true      # also files without an extension whose first line is #!...perl
include = []             # globs relative to the project root; empty = everything
exclude = ["**/.git/**", "**/blib/**", "**/local/**", "**/node_modules/**", "**/t/**", "**/xt/**",
           "**/_build/**", "**/.build/**", "**/cover_db/**"]
jobs = 0                 # 0 = all cores
timeout_per_file = 120   # PPI is slow on pathological files; those are reported as timeouts
max_file_mb = 5          # larger files are skipped and listed in the verdict
max_failed_fraction = 0.02
pretty = false           # true = indented JSON (several times larger)
```

- `**` crosses directories. A bare name like `app.psgi` matches only at the root; use `**/app.psgi`.
- Tests (`t/`, `xt/`) and installed dependencies (`local/`, `blib/`) are excluded by default; remove the
  patterns to include them.

## Output

`data/<path of the source file>.json` (the project's folder structure is mirrored), for example
`data/lib/App.pm.json`:

```json
{ "status": "ok", "source": "lib/App.pm", "file": "lib/App.pm", "encoding": "utf-8", "roundtrip": true,
  "issues": null, "document": { "class": "PPI::Document", "children": [ ... ] } }
```

`status` is `ok`, `ok_with_issues` (PPI left unknown tokens or unmatched braces, listed in `issues`) or
`error` (the file could not be parsed). `roundtrip` says the tree serialises back to the source;
`encoding` is `latin1` when the file was not valid UTF-8.

## Reading the verdict

| Field | Meaning |
|---|---|
| `status` / `exit_code` | `pass` 0, `needs_attention` 2, `fail` 3 (4 = usage error) |
| `files` | `total`, `ok`, `parse_error`, `crashed_or_timeout`, `with_issues`, `not_lossless`, `latin1`, `skipped_large` |
| `problems[]` | why the status is not `pass` |
| `warnings[]` | things that did not change the status (a few parse errors within tolerance, issues, Latin-1 files) |
| `next[]` | concrete next steps |

Per-file results (status, exit code, seconds, error text) are in `_eptakode/units.jsonl`.

## Pitfalls

- A rerun clears `data/` and `_eptakode/` (the recipe is kept). Use `ARGS=--resume` to keep results.
- Symlinked directories inside the project are not followed.
- Perl source that is not valid UTF-8 is read as Latin-1 so no byte is replaced.
- `make extract-test` runs the CLI tests (no Docker, Perl or PPI needed).
