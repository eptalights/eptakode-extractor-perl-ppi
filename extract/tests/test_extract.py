"""CLI tests with a fake `perl` (no Perl, PPI or Docker needed): python3 -m unittest discover -s tests"""

import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from eptakode_extract import cli, recipe, run  # noqa: E402

# Stands in for `perl`: `-MPPI` prints a version; otherwise it behaves like ppi_to_json.pl in single-file mode.
FAKE_PERL = r'''#!/usr/bin/env python3
import json, os, sys
a = sys.argv[1:]
if "-MPPI" in a:
    print("1.281", end=""); sys.exit(0)
def opt(n):
    return a[a.index(n) + 1] if n in a else None
src, out, label = opt("--input"), opt("--output"), opt("--label")
text = open(src, "rb").read().decode("utf-8", "replace")
if "HANG" in text:
    import time; time.sleep(60)
if "CRASH" in text:
    os.kill(os.getpid(), 11)
if "BROKEN" in text:
    os.makedirs(os.path.dirname(out), exist_ok=True)
    json.dump({"status": "error", "source": label, "error": "PPI parse exception"}, open(out, "w"))
    print("writing to -- " + out)
    print("RESULT\tstatus=error\tissues=0\troundtrip=0\tencoding=utf-8\tnodes=0")
    sys.exit(2)
issues = 1 if "ISSUE" in text else 0
rt = 0 if "LOSSY" in text else 1
os.makedirs(os.path.dirname(out), exist_ok=True)
json.dump({"status": "ok_with_issues" if issues else "ok", "source": label, "roundtrip": bool(rt),
           "document": {"class": "PPI::Document", "children": [{"class": "PPI::Token::Word", "content": "x"}]}}, open(out, "w"))
print("writing to -- " + out)
print("RESULT\tstatus=%s\tissues=%d\troundtrip=%d\tencoding=%s\tnodes=%d" % (
    "ok_with_issues" if issues else "ok", issues, rt, "latin1" if "LATIN1" in text else "utf-8", 0 if "EMPTY" in text else 5))
'''


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.src = os.path.join(self.tmp.name, "proj")
        self.out = os.path.join(self.tmp.name, "pack")
        os.makedirs(self.src)
        os.makedirs(self.out)
        self.perl = os.path.join(self.tmp.name, "fakeperl")
        with open(self.perl, "w") as f:
            f.write(FAKE_PERL)
        os.chmod(self.perl, os.stat(self.perl).st_mode | stat.S_IXUSR)
        self.script = os.path.join(self.tmp.name, "ppi_to_json.pl")
        with open(self.script, "w") as f:
            f.write("# fake")
        cli.PERL = self.perl

    def write(self, rel, text="print 1;\n"):
        p = os.path.join(self.src, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w") as f:
            f.write(text)
        return p

    def recipe(self, text=""):
        with open(os.path.join(self.out, "eptakode-extract.toml"), "w") as f:
            f.write("[project]\nname = \"t\"\n[extract]\njobs = 2\ntimeout_per_file = 3\n" + text)

    def go(self, *extra):
        argv = ["run", "--src", self.src, "--out", self.out, "--extractor", self.script, *extra]
        cap = tempfile.TemporaryFile("w+")
        old = sys.stdout
        sys.stdout = cap
        try:
            rc = cli.main(argv)
        finally:
            sys.stdout = old
        cap.seek(0)
        last = [l for l in cap.read().splitlines() if l.strip()][-1]
        return rc, json.loads(last)


class TestCollect(Base):
    def test_selects_perl_files_and_shebang_scripts(self):
        self.write("lib/App.pm"); self.write("bin/tool", "#!/usr/bin/env perl\nprint 1;\n")
        self.write("bin/shell", "#!/bin/sh\necho\n"); self.write("README.md", "x"); self.write("t/basic.t")
        self.write("local/lib/X.pm"); self.write("main.pl")
        units, big = run.collect_units(self.src, [".pl", ".pm", ".t"], [], recipe.DEFAULTS["extract"]["exclude"], 10**6)
        self.assertEqual(sorted(u["unit"] for u in units), ["bin/tool", "lib/App.pm", "main.pl"])

    def test_shebang_scan_can_be_disabled(self):
        self.write("bin/tool", "#!/usr/bin/perl\n"); self.write("a.pl")
        units, _ = run.collect_units(self.src, [".pl"], [], [], 10**6, scan_shebang=False)
        self.assertEqual([u["unit"] for u in units], ["a.pl"])

    def test_include_and_size(self):
        self.write("lib/A.pm"); self.write("other/B.pm"); self.write("lib/Big.pm", "x" * 200)
        units, big = run.collect_units(self.src, [".pm"], ["lib/**"], [], 100)
        self.assertEqual([u["unit"] for u in units], ["lib/A.pm"])
        self.assertEqual([b["unit"] for b in big], ["lib/Big.pm"])


class TestRun(Base):
    def test_clean_run_passes(self):
        self.write("lib/A.pm"); self.write("main.pl"); self.recipe()
        rc, v = self.go()
        self.assertEqual(rc, 0, v)
        self.assertEqual(v["status"], "pass")
        self.assertEqual(v["files"]["ok"], 2)
        self.assertEqual(v["ppi_version"], "1.281")
        self.assertTrue(os.path.exists(os.path.join(self.out, "data", "lib", "A.pm.json")))
        self.assertTrue(os.path.exists(os.path.join(self.out, "_eptakode", "manifest.json")))

    def test_parse_error_over_fraction_needs_attention(self):
        for i in range(5):
            self.write(f"ok{i}.pl")
        self.write("bad.pl", "BROKEN"); self.recipe()
        rc, v = self.go()
        self.assertEqual(rc, 2, v)
        self.assertEqual(v["files"]["parse_error"], 1)
        self.assertTrue(any("could not be parsed" in p for p in v["problems"]))

    def test_parse_error_within_fraction_is_warning(self):
        for i in range(60):
            self.write(f"ok{i}.pl")
        self.write("bad.pl", "BROKEN"); self.recipe()
        rc, v = self.go()
        self.assertEqual(rc, 0, v)
        self.assertTrue(any("within the tolerated" in w for w in v["warnings"]))

    def test_timeout_and_crash(self):
        self.write("ok.pl"); self.write("hang.pl", "HANG"); self.write("boom.pl", "CRASH"); self.recipe()
        rc, v = self.go()
        self.assertEqual(rc, 2, v)
        self.assertEqual(v["files"]["crashed_or_timeout"], 2)
        self.assertTrue(any("timeout_per_file" in n for n in v["next"]))
        self.assertFalse(os.path.exists(os.path.join(self.out, "data", "hang.pl.json")))

    def test_warnings_issues_roundtrip_latin1(self):
        for i in range(30):
            self.write(f"ok{i}.pl")
        self.write("i.pl", "ISSUE"); self.write("l.pl", "LOSSY"); self.write("e.pl", "LATIN1"); self.recipe()
        rc, v = self.go()
        self.assertEqual(rc, 0, v)
        text = " ".join(v["warnings"])
        self.assertIn("parsed with issues", text)
        self.assertIn("round-trip", text)
        self.assertIn("Latin-1", text)

    def test_empty_tree_needs_attention(self):
        self.write("a.pl"); self.write("e.pl", "EMPTY"); self.recipe()
        rc, v = self.go()
        self.assertEqual(rc, 2, v)

    def test_no_files_fails(self):
        self.recipe()
        rc, v = self.go()
        self.assertEqual(rc, 3, v)

    def test_resume_skips_done_and_retries_crashes(self):
        self.write("a.pl"); self.write("boom.pl", "CRASH"); self.recipe()
        self.go()
        self.write("boom.pl", "fixed;")
        rc, v = self.go("--resume")
        self.assertEqual(rc, 0, v)
        self.assertEqual(v["files"]["ok"], 2)
        lines = open(os.path.join(self.out, "_eptakode", "units.jsonl")).read().splitlines()
        self.assertEqual(len(lines), 3)   # a.pl once, boom.pl twice

    def test_rerun_clears_data_but_keeps_recipe(self):
        self.write("a.pl"); self.recipe()
        self.go()
        os.unlink(os.path.join(self.src, "a.pl")); self.write("b.pl")
        rc, v = self.go()
        self.assertEqual(rc, 0, v)
        self.assertFalse(os.path.exists(os.path.join(self.out, "data", "a.pl.json")))
        self.assertTrue(os.path.exists(os.path.join(self.out, "eptakode-extract.toml")))

    def test_ppi_missing_is_usage_error(self):
        self.write("a.pl"); self.recipe()
        cli.PERL = "/nonexistent/perl"
        rc, v = self.go()
        self.assertEqual(rc, 4, v)
        self.assertIn("PPI", v["problems"][0])

    def test_stale_files_in_data_are_flagged(self):
        self.write("a.pl"); self.recipe()
        self.go()
        stale = os.path.join(self.out, "data", "old.pl.json")
        json.dump({"status": "ok", "document": {"class": "PPI::Document", "children": []}}, open(stale, "w"))
        rc, v = self.go("--resume")
        self.assertEqual(rc, 2, v)
        self.assertTrue(any("not accounted for" in p for p in v["problems"]))

    def test_damaged_output_fails(self):
        self.write("a.pl"); self.recipe()
        self.go()
        open(os.path.join(self.out, "data", "a.pl.json"), "w").write("not json")
        rc = subprocess.call([sys.executable, "-m", "eptakode_extract", "verify", "--src", self.src, "--out", self.out],
                             cwd=os.path.dirname(HERE), stdout=subprocess.DEVNULL)
        self.assertEqual(rc, 3)


class TestDetectInit(Base):
    def test_detect_cpan_dist(self):
        self.write("Makefile.PL", "use ExtUtils::MakeMaker;\nrequires 'Moose';\n"); self.write("lib/Foo.pm"); self.write("t/a.t")
        self.write("bin/run", "#!/usr/bin/perl\n")
        d = run_detect = __import__("eptakode_extract.detect", fromlist=["detect"]).detect(self.src)
        self.assertEqual(d["layout"], "cpan-dist")
        self.assertIn("moose", d["frameworks"])
        self.assertEqual(d["counts"]["tests"], 1)
        self.assertEqual(d["counts"]["scripts_no_ext"], 1)

    def test_init_writes_recipe(self):
        self.write("a.pl")
        rc = cli.main(["init", "--src", self.src, "--out", self.out])
        self.assertEqual(rc, 0)
        r = recipe.load(os.path.join(self.out, "eptakode-extract.toml"))
        self.assertEqual(r["extract"]["extensions"][0], ".pl")
        self.assertEqual(r["project"]["name"], "proj")


if __name__ == "__main__":
    unittest.main()
