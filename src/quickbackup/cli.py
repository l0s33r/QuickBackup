"""Human-readable and JSON CLI for local snapshots."""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from collections.abc import Sequence
from pathlib import Path

from . import __version__
from .model import BackupError
from .repository import Repository


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(
        prog="quickbackup", description="Content-addressed local backup snapshots."
    )
    root.add_argument("--repo", type=Path, help="Repository directory (required except for demo)")
    root.add_argument("--json", action="store_true", help="Machine-readable output")
    root.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = root.add_subparsers(dest="command", required=True)
    sub.add_parser("init", help="Initialize a new managed repository")
    sub.add_parser("health", help="Verify the entire repository and report storage statistics")
    sub.add_parser("demo", help="Run a self-contained backup and restore demo in a temporary directory")
    diff = sub.add_parser("diff", help="Compare two snapshot manifests")
    diff.add_argument("name", help="Snapshot set")
    diff.add_argument("before", help="Earlier snapshot ID or unique prefix")
    diff.add_argument("after", help="Later snapshot ID or unique prefix, or latest")
    backup = sub.add_parser("backup", help="Create a named immutable snapshot")
    backup.add_argument("name", help="Snapshot set")
    backup.add_argument("sources", nargs="+", type=Path)
    backup.add_argument("--exclude", action="append", default=[], metavar="GLOB")
    backup.add_argument("--dry-run", action="store_true")
    listing = sub.add_parser("list", help="List snapshots newest first")
    listing.add_argument("name", nargs="?")
    for cmd, help_text in (
        ("inspect", "Show snapshot entries"),
        ("verify", "Verify snapshot metadata and object hashes"),
        ("restore", "Restore into a new directory"),
    ):
        action = sub.add_parser(cmd, help=help_text)
        action.add_argument("name", help="Snapshot set")
        action.add_argument("ref", help="Snapshot ID, unique prefix (8+ hex) or 'latest'")
        if cmd == "restore":
            action.add_argument("destination", type=Path)
            action.add_argument("--dry-run", action="store_true")
    prune = sub.add_parser("prune", help="Plan scoped snapshot retention")
    prune.add_argument("name")
    prune.add_argument("--keep", type=int, required=True)
    prune.add_argument("--apply", action="store_true", help="Apply the plan (default: preview)")
    gc = sub.add_parser("gc", help="Plan reclamation of verified, unreferenced objects")
    gc.add_argument("--apply", action="store_true", help="Apply the plan (default: preview)")
    return root


def execute(args: argparse.Namespace):
    cmd = args.command
    if cmd == "demo":
        return demo()
    repo = Repository(args.repo)
    if cmd == "health":
        return repo.health()
    if cmd == "diff":
        return repo.diff(args.name, args.before, args.after)
    if cmd == "init":
        repo.initialize()
        return {"repository": str(repo.root), "initialized": True}
    if cmd == "backup":
        return repo.backup(args.name, args.sources, args.exclude, dry_run=args.dry_run)
    if cmd == "list":
        return repo.list(args.name)
    if cmd == "inspect":
        return repo.inspect(args.name, args.ref)
    if cmd == "verify":
        return repo.verify(args.name, args.ref)
    if cmd == "restore":
        return repo.restore(args.name, args.ref, args.destination, dry_run=args.dry_run)
    if cmd == "prune":
        return repo.prune(args.name, args.keep, apply=args.apply)
    if cmd == "gc":
        return repo.gc(apply=args.apply)
    raise BackupError(f"Unknown command: {cmd}")


def demo() -> dict:
    """Operate only on newly created synthetic files; discard them after verification."""
    with tempfile.TemporaryDirectory(prefix="quickbackup-demo-") as temporary:
        root = Path(temporary)
        source = root / "notes"
        source.mkdir()
        payload = b"first version\n"
        (source / "journal.txt").write_bytes(payload)
        (source / "copy.txt").write_bytes(payload)
        repo = Repository(root / "vault")
        repo.initialize()
        first = repo.backup("demo", [source])
        (source / "journal.txt").write_bytes(b"second version\n")
        second = repo.backup("demo", [source])
        diff = repo.diff("demo", first["snapshot"], second["snapshot"])
        health = repo.health()
        restored = root / "recovered"
        repo.restore("demo", first["snapshot"], restored)
        if (restored / "notes" / "journal.txt").read_bytes() != payload:
            raise BackupError("Demo restore verification failed.")
        return {
            "first_snapshot": first["snapshot"],
            "second_snapshot": second["snapshot"],
            "first_new_objects": first["new_objects"],
            "second_new_objects": second["new_objects"],
            "changed_paths": diff["changed"],
            "deduplicated_bytes": health["deduplicated_bytes"],
            "restored_original_bytes": True,
        }


def print_result(command: str, result) -> None:
    if command == "list":
        if not result:
            print("No snapshots.")
            return
        print(f"{'SNAPSHOT':12}  {'SET':20}  {'CREATED (UTC)':26}  {'FILES':>8}  {'BYTES':>12}")
        for item in result:
            print(
                f"{item['snapshot'][:12]:12}  {item['set']:20}  {item['created'][:26]:26}  "
                f"{item['files']:8}  {item['logical_bytes']:12}"
            )
        return
    print(f"QUICKBACKUP / {command.upper()}")
    for key, value in result.items():
        if key == "entries":
            for entry in value:
                print(f"  {entry['kind']:4} {entry['path']} {entry.get('size', '')}")
        elif isinstance(value, list):
            print(f"  {key:<16} {len(value)}")
            for item in value:
                print(f"    {item}")
        else:
            print(f"  {key:<16} {value}")


def main(argv: Sequence[str] | None = None) -> int:
    root = parser()
    args = root.parse_args(argv)
    if args.command != "demo" and args.repo is None:
        root.error("--repo PATH is required for this command")
    if args.command == "demo" and args.repo is not None:
        root.error("demo always uses an isolated temporary repository; omit --repo")
    try:
        result = execute(args)
        if args.json:
            print(json.dumps({"status": "ok", "result": result}, ensure_ascii=True))
        else:
            print_result(args.command, result)
        return 0
    except (BackupError, OSError) as exc:
        if args.json:
            print(json.dumps({"status": "error", "error": str(exc)}, ensure_ascii=True))
        else:
            print(f"quickbackup: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("quickbackup: interrupted", file=sys.stderr)
        return 130
