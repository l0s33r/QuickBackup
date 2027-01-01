from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


class CliTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.repo = self.root / "repo"
        self.src = self.root / "notes.txt"
        self.src.write_bytes(b"real CLI end-to-end\n")
        self.env = os.environ.copy()
        self.env["PYTHONPATH"] = str(Path(__file__).resolve().parents[1] / "src")

    def cli(self, *args, code=0):
        result = subprocess.run(
            [sys.executable, "-m", "quickbackup", "--repo", str(self.repo), "--json", *args],
            text=True,
            capture_output=True,
            env=self.env,
            check=False,
        )
        self.assertEqual(result.returncode, code, result.stdout + result.stderr)
        return json.loads(result.stdout)

    def test_installed_entrypoint_workflow(self):
        self.cli("init")
        plan = self.cli("backup", "notes", str(self.src), "--dry-run")["result"]
        self.assertTrue(plan["dry_run"])
        self.assertEqual(self.cli("list")["result"], [])
        snapshot = self.cli("backup", "notes", str(self.src))["result"]
        self.assertEqual(snapshot["new_objects"], 1)
        self.assertEqual(self.cli("list", "notes")["result"][0]["snapshot"], snapshot["snapshot"])
        self.assertEqual(self.cli("verify", "notes", "latest")["result"]["files"], 1)
        destination = self.root / "restored"
        self.cli("restore", "notes", "latest", str(destination))
        self.assertEqual((destination / "notes.txt").read_bytes(), self.src.read_bytes())
        failure = self.cli("restore", "notes", "latest", str(destination), code=1)
        self.assertEqual(failure["status"], "error")
        self.assertEqual(self.cli("prune", "notes", "--keep", "1")["result"]["removed"], [])
        self.assertEqual(self.cli("gc")["result"]["objects"], 0)


    def test_health_and_diff_cli(self):
        self.cli("init")
        first = self.cli("backup", "notes", str(self.src))["result"]
        self.src.write_bytes(b"changed!")
        self.cli("backup", "notes", str(self.src))
        stats = self.cli("health")["result"]
        self.assertEqual(stats["snapshots"], 2)
        self.assertEqual(stats["referenced_objects"], 2)
        self.assertEqual(
            self.cli("diff", "notes", first["snapshot"], "latest")["result"]["changed"],
            ["notes.txt"],
        )

    def test_demo_is_isolated_and_requires_no_repository(self):
        cmd = [sys.executable, "-m", "quickbackup"]
        result = subprocess.run(
            [*cmd, "--json", "demo"], cwd=self.root, text=True,
            capture_output=True, env=self.env, check=True,
        )
        self.assertTrue(json.loads(result.stdout)["result"]["restored_original_bytes"])
        self.assertEqual(sorted(p.name for p in self.root.iterdir()), ["notes.txt"])
        invalid = subprocess.run(
            [*cmd, "--repo", str(self.repo), "demo"], cwd=self.root, text=True,
            capture_output=True, env=self.env, check=False,
        )
        self.assertEqual(invalid.returncode, 2)
        self.assertFalse(self.repo.exists())

    @unittest.skipIf(os.name == "nt", "Windows disallows colons in file names")
    def test_excluded_nonportable_paths_do_not_abort_backup(self):
        self.cli("init")
        source = self.root / "source"
        source.mkdir()
        (source / "keep.txt").write_text("keep", encoding="utf-8")
        (source / "transient:trace.log").write_text("log", encoding="utf-8")
        excluded_dir = source / "cache:build"
        excluded_dir.mkdir()
        (excluded_dir / "temporary.txt").write_bytes(b"temporary")
        patterns = ("--exclude", "*.log", "--exclude", "source/cache:build")

        plan = self.cli("backup", "project", str(source), *patterns, "--dry-run")["result"]
        self.assertEqual(plan["files"], 1)
        self.assertEqual(self.cli("list")["result"], [])
        snapshot = self.cli("backup", "project", str(source), *patterns)["result"]
        self.assertEqual(snapshot["files"], 1)
        self.assertEqual(self.cli("verify", "project", "latest")["result"]["files"], 1)
        destination = self.root / "restored"
        self.cli("restore", "project", "latest", str(destination))
        self.assertEqual(
            sorted(p.name for p in (destination / "source").iterdir()), ["keep.txt"]
        )
        for dry_run in ((), ("--dry-run",)):
            failure = self.cli("backup", "invalid", str(source), *dry_run, code=1)
            self.assertEqual(failure["status"], "error")
            self.assertIn("Unsafe or non-portable snapshot path", str(failure))
        self.assertEqual(self.cli("list", "invalid")["result"], [])


if __name__ == "__main__":
    unittest.main()
