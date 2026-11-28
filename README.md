# eptakode-extractor-perl

Full-depth PPI parser tree → JSON extractor for Perl source code.

Walks every single element in the PPI parse tree — from `PPI::Document` down through every `Statement`, `Structure`, and leaf `Token` — and serializes it as a complete, nested JSON document. Nothing is omitted.

---

## Quick start: extract a Perl project

The recommended way to extract a project. The only thing you need on your machine is [Docker](https://www.docker.com/).
Perl and PPI live in the image; the project you point it at is mounted read-only and never modified, and
its CPAN dependencies do not need to be installed (PPI never runs your code).

```bash
# 1. Build the image once
make extract-image

# 2. Write a starting recipe, then adjust include/exclude if you want part of the project
make extract-init PROJECT=/path/to/project PACK=/path/to/pack
$EDITOR /path/to/pack/eptakode-extract.toml

# 3. Extract and verify
make extract-run  PROJECT=/path/to/project PACK=/path/to/pack
```

* `PROJECT` is the Perl source folder (mounted read-only). `PACK` is the output folder, created if missing; use one per project.
* Extra flags go in `ARGS`, for example `ARGS=--resume`. `PERL_VERSION` (default 5.40) picks the image's Perl.
* The last line of stdout is a JSON verdict (`status`, `exit_code`, counts, `problems`, `next`). Exit code `0` means the
  pack is verified, `2` needs attention, `3` failed, `4` is a usage error.

```text
<PACK>/
├── eptakode-extract.toml   # the recipe you edit
├── data/                   # one JSON per source file, mirroring the project (hand this to eptakode-python)
└── _eptakode/              # metadata only: manifest.json, units.jsonl, recipe.toml
```

Each file runs in its own process with a timeout, so a file that hangs or crashes PPI costs only that file.
Files that are not valid UTF-8 are read as Latin-1, and each JSON records whether the tree round-trips to the
source (`roundtrip`). [AGENTS.md](AGENTS.md) has the recipe reference and the verdict fields; `make extract-test`
runs the CLI tests (no Docker needed).

The commands below (`docker-extract-dir`, `docker-extract-file`) are the manual way to run the script on one
file or folder.

---

Runs inside Docker. No Perl runtime required on the host.

---

## Quick start

```bash
# Build the Docker image (one-time)
make docker-build

# Extract a single Perl file → stdout
make docker-extract-file FILE=/path/to/script.pl

# Extract an entire directory tree → output/ (one .json per file, mirrors structure)
make docker-extract-dir DIR=/path/to/perl/project

# Interactive shell inside the container
make docker-shell
```

---

## Output format

Every file produces a JSON document with this structure:

### Single file mode

```json
{
  "status": "ok",
  "file": "/path/to/script.pl",
  "document": {
    "class": "PPI::Document",
    "line": null,
    "column": null,
    "significant": true,
    "content": "package Foo;\n...",
    "children": [...]
  }
}
```

### Directory mode (recursive)

Each input file is written to its own JSON file under `--output`, mirroring the original directory structure. An `index.json` summary is also written.

**Input:**
```
src/
├── lib/
│   └── App.pm
├── main.pl
└── t/
    └── test.t
```

**Output (with `--output out/`):**
```
out/
├── index.json
├── lib/
│   └── App.pm.json
├── main.pl.json
└── t/
    └── test.t.json
```

**Per-file JSON** (same format as single-file mode):
```json
{
  "status": "ok",
  "file": "lib/App.pm",
  "document": {
    "class": "PPI::Document",
    ...
  }
}
```

**index.json:**
```json
{
  "input": "/path/to/src",
  "output_dir": "/path/to/out",
  "total": 3,
  "success": 3,
  "with_issues": 0,
  "errors": 0,
  "files": [
    { "file": "lib/App.pm", "status": "ok" },
    { "file": "main.pl",   "status": "ok" },
    { "file": "t/test.t",  "status": "ok" }
  ]
}
```

---

## Node schema

Every element in the tree carries these fields:

| Field          | Type            | Description                                                 |
|----------------|-----------------|-------------------------------------------------------------|
| `class`        | string          | PPI class name (`PPI::Statement::Package`, `PPI::Token::Word`, etc.) |
| `line`         | integer or null | Start line number (1-based)                                 |
| `column`       | integer or null | Start column number (1-based)                               |
| `significant`  | boolean         | PPI significance flag                                       |
| `content`      | string          | Raw source text spanning this element                       |
| `children`     | array           | Child elements (only on `PPI::Node` subclasses; empty if leaf) |

Each file's JSON also carries `roundtrip` (the tree serialises back to the source), `encoding` (`utf-8`, or `latin1`
when the file was not valid UTF-8) and, for a failed parse, `status: "error"` with the message. In single-file mode
with `--output`, the script exits `2` on a parse error and prints `writing to -- <file>` and a `RESULT` summary line
on stdout, which `make extract-*` reads.

---

## What gets extracted

Every PPI element type that exists in the source file:

| Category          | PPI classes captured                                         |
|-------------------|--------------------------------------------------------------|
| Packages          | `PPI::Statement::Package`                                    |
| Subroutines       | `PPI::Statement::Sub` (including attributes, prototypes)     |
| Variables         | `PPI::Statement::Variable` (declarations, defaults)          |
| Modules/includes  | `PPI::Statement::Include` (`use`, `require`, `no`)           |
| Control flow      | `PPI::Statement::Compound` (if/while/for/foreach/unless)     |
| Blocks            | `PPI::Structure::Block`, `PPI::Structure::Condition`         |
| Lists             | `PPI::Structure::List` (array/hash constructors)             |
| Expressions       | `PPI::Statement::Expression`                                 |
| Symbols           | `PPI::Token::Symbol` (`$scalar`, `@array`, `%hash`, `*glob`) |
| Literals          | `PPI::Token::Number`, `PPI::Token::Quote::Single/Double`     |
| Regex             | `PPI::Token::Regexp::Match/Substitute`                       |
| Operators         | `PPI::Token::Operator` (every operator, cast, dereference)   |
| Magic             | `PPI::Token::Magic` (`__FILE__`, `__LINE__`, `__PACKAGE__`)  |
| POD / comments    | `PPI::Token::Pod`, `PPI::Token::Comment`                     |
| Whitespace        | `PPI::Token::Whitespace` (spaces, tabs, newlines)            |
| Structure         | `PPI::Token::Structure` (braces, brackets, semicolons)       |
| Heredocs          | `PPI::Token::HereDoc`                                        |
| Data              | `PPI::Statement::Data` (`__DATA__` / `__END__`)              |
| Labels            | `PPI::Token::Label`                                          |
| Scheduled blocks  | `PPI::Statement::Scheduled` (BEGIN/END/CHECK/INIT)           |
| Errors            | `PPI::Token::Unknown`, `PPI::Statement::Unmatched`           |

---

## Fault tolerance

- **Directory mode**: each file is processed independently in a protective `eval` block. One broken file never stops the batch. Each file is written individually — errors appear only for the failing file.
- **Parse errors**: PPI is lenient — it produces a tree for malformed code, marking unparseable sections as `PPI::Token::Unknown`. The script surfaces these as an `issues` array and sets `status` to `ok_with_issues`.
- **I/O errors**: unreadable files produce an `error` entry with `status: "error"` and the OS error message in the per-file JSON.
- **Crash safety**: any Perl-level exception during a single file's processing is caught and reported without affecting other files.

---

## CLI options

```
Usage: ppi_to_json.pl [OPTIONS]

Options:
  --input <file|dir>    Perl source file or directory (required unless STDIN)
  --output <file|dir>   Output path:
                          Single file → writes that single JSON file.
                          Directory    → mirrors input tree (each .pl→.json, plus index.json).
                        Omitted → writes to STDOUT.
  --pattern <regex>     Filter files in directory mode (default: \.(pl|pm|t|psgi|cgi)$)
  --label <name>        Path stored in the JSON for a single file (default: --input); used by `make extract-*`
  --nopretty            Compact JSON output
  --help                Show this message
```

### STDIN mode

```bash
echo 'print "hello\n";' | make docker-shell
# inside container:
perl /extractor/ppi_to_json.pl
```

Or pipe through Docker:

```bash
echo 'my $x = 1;' | docker run --rm -i -v ${PWD}:/extractor eptakode-perl-extractor \
  perl /extractor/ppi_to_json.pl
```

---

## Docker

```Dockerfile
FROM perl:5.40
RUN cpanm -n PPI
```

The only non-core dependency is `PPI` (Perl Parsing Interface). `JSON::PP` ships with Perl 5.14+.

### Makefile targets

| Target                | Purpose                                              |
|-----------------------|------------------------------------------------------|
| `docker-build`        | Build the `eptakode-perl-extractor` image          |
| `docker-shell`        | Interactive bash shell inside the container          |
| `docker-extract-file` | Extract a single file: `make docker-extract-file FILE=foo.pl` |
| `docker-extract-dir`  | Extract a directory: `make docker-extract-dir DIR=src/`       |

---

## Integration with eptakode-python

This extractor is the first stage in the Eptakode pipeline:

```
Perl source  →  ppi_to_json.pl  →  full PPI JSON  →  eptakode-python  →  Sophia IR
```

The JSON output is a complete, lossless serialization of the PPI tree. The Python tool (`eptakode-python`) consumes this JSON and lifts it into the Sophia intermediate representation.
