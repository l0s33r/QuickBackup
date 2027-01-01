from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from quickbackup.model import BackupError, Snapshot, canonical, digest
from quickbackup.repository import Repository


class RepositoryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.source = self.root / "src"
        self.source.mkdir()
        (self.source / "data").write_bytes(b"\x00hello\xff")
        (self.source / "duplicate").write_bytes(b"\x00hello\xff")
        (self.source / "empty").mkdir()
        self.repo = Repository(self.root / "backups")
        self.repo.initialize()

    def objects(self) -> list[Path]:
        return sorted(self.repo.objects.iterdir())

    def manifest(self, snap: str) -> Path:
        return self.repo.snapshots / f"{snap}.json"

    def backup(self, name="project"):
        return self.repo.backup(name, [self.source])

    def test_round_trip_and_empty_directories(self):
        first = self.backup()
        self.assertEqual(first["new_objects"], 1)
        self.assertEqual(first["files"], 2)
        self.assertEqual(first["logical_bytes"], 14)
        self.assertEqual(first["new_bytes"], 7)
        self.assertEqual(len(self.objects()), 1)
        self.assertEqual(self.repo.verify("project", "latest")["objects"], 1)
        out = self.root / "restored"
        self.repo.restore("project", first["snapshot"][:12], out)
        self.assertEqual((out / "src" / "data").read_bytes(), b"\x00hello\xff")
        self.assertEqual((out / "src" / "duplicate").read_bytes(), b"\x00hello\xff")
        self.assertTrue((out / "src" / "empty").is_dir())

    def test_incremental_object_reuse_and_exact_old_restore(self):
        first = self.backup()
        (self.source / "data").write_bytes(b"new")
        second = self.backup()
        self.assertNotEqual(first["snapshot"], second["snapshot"])
        self.assertEqual(second["new_objects"], 1)
        self.assertEqual(second["new_bytes"], 3)
        self.assertEqual(len(self.objects()), 2)
        old = self.root / "old"
        self.repo.restore("project", first["snapshot"], old)
        self.assertEqual((old / "src" / "data").read_bytes(), b"\x00hello\xff")
        new = self.root / "new"
        self.repo.restore("project", "latest", new)
        self.assertEqual((new / "src" / "data").read_bytes(), b"new")

    def test_health_verifies_all_snapshots_and_reports_storage(self):
        self.backup()
        self.backup("other")
        orphan = self.repo.objects / digest(b"orphan")
        orphan.write_bytes(b"orphan")
        (self.repo.objects / "unrelated.txt").write_bytes(b"keep")
        (self.repo.objects / ".pending-object").write_bytes(b"partial")
        (self.repo.snapshots / ".pending-snapshot").write_bytes(b"partial")
        stats = self.repo.health()
        self.assertEqual(stats["snapshots"], 2)
        self.assertEqual(stats["sets"], 2)
        self.assertEqual(stats["file_versions"], 4)
        self.assertEqual(stats["logical_bytes"], 28)
        self.assertEqual(stats["referenced_bytes"], 7)
        self.assertEqual(stats["deduplicated_bytes"], 21)
        self.assertEqual(stats["referenced_objects"], 1)
        self.assertEqual(stats["unreferenced_objects"], 1)
        self.assertEqual(stats["unreferenced_bytes"], 6)
        self.assertEqual(stats["managed_object_bytes"], 13)
        self.assertEqual(stats["unknown_paths"], ["objects/unrelated.txt"])
        self.assertEqual(stats["pending_paths"], [
            "objects/.pending-object", "snapshots/.pending-snapshot"
        ])
        self.assertTrue(orphan.exists())
        orphan.write_bytes(b"damaged")
        with self.assertRaisesRegex(BackupError, "Integrity"):
            self.repo.health()

    def test_health_validates_every_set_and_missing_objects(self):
        self.backup()
        (self.source / "data").write_bytes(b"second set unique")
        self.backup("other")
        (self.repo.objects / digest(b"second set unique")).unlink()
        with self.assertRaisesRegex(BackupError, "Missing object"):
            self.repo.health()

    def test_health_empty_repository(self):
        stats = self.repo.health()
        self.assertEqual(stats["snapshots"], 0)
        self.assertEqual(stats["logical_bytes"], 0)
        self.assertEqual(stats["deduplicated_bytes"], 0)

    def test_diff_reports_add_remove_change_and_unchanged(self):
        first = self.backup()
        (self.source / "duplicate").unlink()
        (self.source / "data").write_bytes(b"new")
        (self.source / "added").write_bytes(b"a")
        second = self.backup()
        result = self.repo.diff("project", first["snapshot"][:12], "latest")
        self.assertEqual(result["before"], first["snapshot"])
        self.assertEqual(result["after"], second["snapshot"])
        self.assertEqual(result["added"], ["src/added"])
        self.assertEqual(result["removed"], ["src/duplicate"])
        self.assertEqual(result["changed"], ["src/data"])
        self.assertEqual(result["unchanged"], 2)
        self.assertEqual(result["logical_bytes_delta"], -10)
        self.assertEqual(self.repo.diff("project", "latest", "latest")["changed"], [])

    def test_dry_run_does_not_publish(self):
        value = self.repo.backup("project", [self.source], dry_run=True)
        self.assertTrue(value["dry_run"])
        self.assertEqual(value["logical_bytes"], 14)
        self.assertEqual(self.repo.list(), [])
        self.assertEqual(self.objects(), [])
        self.assertFalse(self.repo.lockfile.exists())

    def test_exclusion_and_multiple_source_roots(self):
        other = self.root / "notes.txt"
        other.write_text("world")
        self.repo.backup("project", [self.source, other], excludes=["duplicate", "*/empty"])
        out = self.root / "restore"
        self.repo.restore("project", "latest", out)
        self.assertFalse((out / "src" / "duplicate").exists())
        self.assertFalse((out / "src" / "empty").exists())
        self.assertEqual((out / "notes.txt").read_text(), "world")

    def test_case_colliding_source_labels_fail_without_manifest(self):
        left = self.root / "left"
        right = self.root / "right"
        left.mkdir()
        right.mkdir()
        a, b = left / "a", right / "A"
        a.write_bytes(b"one")
        b.write_bytes(b"two")
        with self.assertRaisesRegex(BackupError, "Duplicate"):
            self.repo.backup("project", [a, b])
        self.assertEqual(self.repo.list(), [])

    def test_source_with_dotdot_is_resolved(self):
        child = self.source / "empty" / ".." / "data"
        self.repo.backup("project", [child])
        entries = self.repo.inspect("project", "latest")["entries"]
        self.assertEqual(entries[0]["path"], "data")

    def test_traversal_and_missing_parent_rejected_even_if_manifest_rehashed(self):
        for path, message in [
            ("../escape", "Unsafe"),
            ("/escape", "Unsafe"),
            ("x/../escape", "Unsafe"),
            ("C:/escape", "Unsafe"),
            ("x\\\\escape", "Unsafe"),
            ("x/child", "parent"),
            ("AUX.txt", "Unsafe"),
        ]:
            with self.subTest(path=path):
                raw = {
                    "version": 1,
                    "set": "project",
                    "created": "2026-01-01T00:00:00+00:00",
                    "entries": [{"path": path, "kind": "dir"}],
                }
                payload = canonical(raw)
                sha = digest(payload)
                manifest = self.manifest(sha)
                manifest.write_bytes(payload)
                with self.assertRaisesRegex(BackupError, message):
                    self.repo.restore("project", sha, self.root / "restore")
                self.assertFalse((self.root / "restore").exists())
                manifest.unlink()

    def test_drive_and_case_conflicts_in_manifest(self):
        raw = {
            "version": 1,
            "set": "project",
            "created": "2026-01-01T00:00:00+00:00",
            "entries": [{"path": "One", "kind": "dir"}, {"path": "one", "kind": "dir"}],
        }
        with self.assertRaisesRegex(BackupError, "case-colliding"):
            Snapshot.decode(canonical(raw))

    def test_corrupt_object_detected_and_no_restore_directory(self):
        self.backup()
        obj = self.objects()[0]
        obj.write_bytes(b"corrupt")
        with self.assertRaisesRegex(BackupError, "Integrity"):
            self.repo.verify("project", "latest")
        with self.assertRaisesRegex(BackupError, "Integrity"):
            self.repo.restore("project", "latest", self.root / "out")
        self.assertFalse((self.root / "out").exists())
        with self.assertRaisesRegex(BackupError, "Integrity"):
            self.backup()
        self.assertEqual(len(self.repo.list()), 1)

    def test_missing_object_detected(self):
        self.backup()
        self.objects()[0].unlink()
        with self.assertRaisesRegex(BackupError, "Missing object"):
            self.repo.verify("project", "latest")

    def test_tampered_manifest_is_fail_closed(self):
        result = self.backup()
        path = self.manifest(result["snapshot"])
        data = json.loads(path.read_bytes())
        data["set"] = "other"
        path.write_bytes(canonical(data))
        for operation in (
            lambda: self.repo.list(),
            lambda: self.repo.gc(apply=True),
            lambda: self.repo.prune("project", 1, apply=True),
        ):
            with self.assertRaisesRegex(BackupError, "metadata checksum"):
                operation()
        self.assertEqual(len(self.objects()), 1)

    def test_restore_never_overwrites_existing_even_empty(self):
        self.backup()
        for content in [False, True]:
            out = self.root / f"out-{content}"
            out.mkdir()
            if content:
                (out / "precious").write_bytes(b"safe")
            with self.assertRaisesRegex(BackupError, "already exists"):
                self.repo.restore("project", "latest", out)
            self.assertTrue(out.is_dir())
            if content:
                self.assertEqual((out / "precious").read_bytes(), b"safe")

    def test_restore_dry_run_verifies_without_creating_target(self):
        self.backup()
        out = self.root / "out"
        self.assertTrue(self.repo.restore("project", "latest", out, dry_run=True)["dry_run"])
        self.assertFalse(out.exists())

    def test_prune_and_gc_are_scoped_and_explicit(self):
        first = self.backup()
        self.backup("important")
        (self.source / "data").write_bytes(b"new")
        (self.source / "duplicate").unlink()
        second = self.backup()
        unrelated = self.repo.root / "external.zip"
        unrelated.write_bytes(b"not managed")
        unrelated_inside = self.repo.objects / "unrelated.tar"
        unrelated_inside.write_bytes(b"not managed")
        dry = self.repo.prune("project", keep=1)
        self.assertEqual(dry["removed"], [first["snapshot"]])
        self.assertTrue(self.manifest(first["snapshot"]).exists())
        self.repo.prune("project", keep=1, apply=True)
        self.assertEqual([s["snapshot"] for s in self.repo.list("project")], [second["snapshot"]])
        self.assertEqual(len(self.repo.list("important")), 1)
        self.assertEqual(self.repo.gc(apply=True)["objects"], 0)
        self.assertTrue(unrelated.exists())
        self.assertTrue(unrelated_inside.exists())
        self.assertEqual(len(self.objects()), 3)

    def test_gc_preview_and_apply_remove_only_unreferenced_objects(self):
        self.backup()
        (self.source / "data").write_bytes(b"new")
        (self.source / "duplicate").unlink()
        self.backup()
        self.repo.prune("project", keep=1, apply=True)
        self.assertEqual(self.repo.gc()["objects"], 1)
        self.assertEqual(len(self.objects()), 2)
        self.assertEqual(self.repo.gc(apply=True)["reclaimed_bytes"], 7)
        self.assertEqual(len(self.objects()), 1)
        self.repo.verify("project", "latest")

    def test_prune_will_not_delete_old_snapshot_when_retained_copy_corrupt(self):
        first = self.backup()
        (self.source / "data").write_bytes(b"new")
        self.backup()
        (self.repo.objects / digest(b"new")).write_bytes(b"bad")
        with self.assertRaisesRegex(BackupError, "Integrity"):
            self.repo.prune("project", 1, apply=True)
        self.assertTrue(self.manifest(first["snapshot"]).exists())

    def test_gc_refuses_unrecognized_snapshot_metadata(self):
        self.backup()
        orphan = self.repo.objects / digest(b"orphan")
        orphan.write_bytes(b"orphan")
        (self.repo.snapshots / "renamed.json").write_bytes(b"unexpected")
        with self.assertRaisesRegex(BackupError, "Unexpected file"):
            self.repo.gc(apply=True)
        self.assertTrue(orphan.exists())

    def test_restore_copy_failure_cleans_only_created_destination(self):
        self.backup()
        out = self.root / "out"
        sibling = self.root / "precious"
        sibling.write_bytes(b"keep")
        original = self.repo._verify_object

        def fail_copy(sha256, size=None, target=None):
            if target is not None:
                target.write(b"partial")
                raise BackupError("simulated copy failure")
            return original(sha256, size, target)

        with patch.object(self.repo, "_verify_object", side_effect=fail_copy):
            with self.assertRaisesRegex(BackupError, "simulated copy failure"):
                self.repo.restore("project", "latest", out)
        self.assertFalse(out.exists())
        self.assertEqual(sibling.read_bytes(), b"keep")

    def test_gc_fail_closed_on_corrupt_reachable_object(self):
        self.backup()
        orphan = self.repo.objects / digest(b"orphan")
        orphan.write_bytes(b"orphan")
        (self.repo.objects / digest(b"\x00hello\xff")).write_bytes(b"bad")
        with self.assertRaisesRegex(BackupError, "Integrity"):
            self.repo.gc(apply=True)
        self.assertTrue(orphan.exists())

    def test_reject_zero_retention(self):
        self.backup()
        with self.assertRaisesRegex(BackupError, "at least one"):
            self.repo.prune("project", 0, apply=True)
        self.assertEqual(len(self.repo.list()), 1)

    def test_stale_lock_is_never_broken_automatically(self):
        self.repo.lockfile.write_text("pid=0\n")
        with self.assertRaisesRegex(BackupError, "locked"):
            self.backup()
        self.assertTrue(self.repo.lockfile.exists())

    def test_no_repo_recursion(self):
        with self.assertRaisesRegex(BackupError, "overlaps"):
            self.repo.backup("project", [self.root])
        with self.assertRaisesRegex(BackupError, "overlaps"):
            self.repo.backup("project", [self.repo.objects])

    def test_ref_is_scoped_to_set(self):
        first = self.backup()
        with self.assertRaisesRegex(BackupError, "not found"):
            self.repo.verify("unrelated", first["snapshot"])

    def test_symlink_rejected_without_following(self):
        link = self.source / "link"
        try:
            link.symlink_to(self.source / "data")
        except OSError as exc:
            self.skipTest(f"Symlink unavailable: {exc}")
        with self.assertRaisesRegex(BackupError, "Symbolic links"):
            self.backup()
        self.assertEqual(self.repo.list(), [])

    def test_init_refuses_existing_store(self):
        with self.assertRaisesRegex(BackupError, "already exists"):
            self.repo.initialize()
        self.assertEqual(self.repo.list(), [])

    def test_cancel_after_object_write_never_publishes_manifest(self):
        from quickbackup import repository

        original = repository._atomic_write

        def fail_snap(path, data):
            if path.parent == self.repo.snapshots:
                raise KeyboardInterrupt
            original(path, data)

        with patch.object(repository, "_atomic_write", side_effect=fail_snap):
            with self.assertRaises(KeyboardInterrupt):
                self.backup()
        self.assertEqual(self.repo.list(), [])
        self.assertFalse(self.repo.lockfile.exists())
        self.assertEqual(self.repo.gc(apply=True)["objects"], 1)

    def test_source_changed_after_copy_refuses_snapshot(self):
        from quickbackup import repository

        original = repository._stream

        def mutate(handle, target=None):
            result = original(handle, target)
            if target is not None:
                with open(handle.name, "ab") as writer:
                    writer.write(b"x")
            return result

        with patch.object(repository, "_stream", side_effect=mutate):
            with self.assertRaisesRegex(BackupError, "Source changed"):
                self.backup()
        self.assertEqual(self.repo.list(), [])
        self.assertFalse(self.repo.lockfile.exists())

    @unittest.skipUnless(os.name == "posix", "FIFO support is POSIX-only")
    def test_fifo_rejected_without_blocking(self):
        os.mkfifo(self.source / "pipe")
        with self.assertRaisesRegex(BackupError, "special file"):
            self.backup()
        self.assertEqual(self.repo.list(), [])


if __name__ == "__main__":
    unittest.main()
