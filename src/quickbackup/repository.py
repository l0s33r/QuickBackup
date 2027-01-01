"""Repository operations: immutable objects, snapshot commits, restore and retention."""

from __future__ import annotations

import fnmatch
import hashlib
import os
import re
import shutil
import stat
import tempfile
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import BinaryIO

from .model import (
    HEX,
    BackupError,
    Entry,
    Snapshot,
    digest,
    portable_key,
    portable_path,
    validate_set,
)

CHUNK = 1024 * 1024
MARKER = b'{"format":"quickbackup","version":1}\n'


def _reparse(info: os.stat_result) -> bool:
    return bool(
        getattr(info, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
    )


def _regular(path: Path) -> bool:
    info = path.lstat()
    return stat.S_ISREG(info.st_mode) and not _reparse(info)


def _directory(path: Path) -> bool:
    info = path.lstat()
    return stat.S_ISDIR(info.st_mode) and not _reparse(info)


def _exists(path: Path) -> bool:
    return os.path.lexists(path)


def _sync_directory(path: Path) -> None:
    # Windows does not expose a portable directory fsync through Python.
    if os.name == "posix":
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def _atomic_write(path: Path, data: bytes) -> None:
    fd, tmp_name = tempfile.mkstemp(prefix=".pending-", dir=path.parent)
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
        _sync_directory(path.parent)
    finally:
        tmp.unlink(missing_ok=True)


def _stream(source: BinaryIO, target: BinaryIO | None = None) -> tuple[str, int]:
    sha = hashlib.sha256()
    size = 0
    while chunk := source.read(CHUNK):
        sha.update(chunk)
        size += len(chunk)
        if target is not None:
            target.write(chunk)
    return sha.hexdigest(), size


def _fingerprint(info: os.stat_result) -> tuple[int, ...]:
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


class Repository:
    """A single-writer repository. Public operations acquire an exclusive local lock."""

    def __init__(self, root: Path | str):
        self.root = Path(root).expanduser().resolve()
        self.store = self.root / ".quickbackup"
        self.objects = self.store / "objects"
        self.snapshots = self.store / "snapshots"
        self.lockfile = self.store / "lock"

    def initialize(self) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        # No takeover of arbitrary pre-existing directories, even if empty.
        try:
            self.store.mkdir(mode=0o700)
        except FileExistsError as exc:
            raise BackupError(f"Repository directory already exists: {self.store}") from exc
        try:
            self.objects.mkdir()
            self.snapshots.mkdir()
            _atomic_write(self.store / "format.json", MARKER)
            _sync_directory(self.root)
        except BaseException:
            # Only the directory we just created; never roll back the user's root.
            shutil.rmtree(self.store)
            raise

    def _check(self) -> None:
        try:
            if not all(_directory(path) for path in (self.store, self.objects, self.snapshots)):
                raise BackupError("Invalid repository directories (symlinks are not allowed).")
            marker = self.store / "format.json"
            if not _regular(marker) or marker.read_bytes() != MARKER:
                raise BackupError("Unsupported or invalid repository format.")
        except FileNotFoundError as exc:
            raise BackupError(
                "Repository is not initialized. Run 'quickbackup init' first."
            ) from exc

    @contextmanager
    def _locked(self) -> Iterator[None]:
        self._check()
        try:
            fd = os.open(self.lockfile, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError as exc:
            raise BackupError(
                "Repository is locked. Never remove a lock while a process is active."
            ) from exc
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(f"pid={os.getpid()}\n")
            yield
        finally:
            self.lockfile.unlink(missing_ok=True)

    def _object(self, sha256: str) -> Path:
        if not HEX.fullmatch(sha256):
            raise BackupError("Invalid object ID.")
        return self.objects / sha256

    def _verify_object(
        self, sha256: str, size: int | None = None, target: BinaryIO | None = None
    ) -> int:
        path = self._object(sha256)
        try:
            if not _regular(path):
                raise BackupError(f"Object is not a regular file: {sha256}")
            with path.open("rb") as handle:
                actual, length = _stream(handle, target)
        except FileNotFoundError as exc:
            raise BackupError(f"Missing object: {sha256}") from exc
        if actual != sha256 or (size is not None and length != size):
            raise BackupError(f"Integrity check failed for object {sha256}")
        return length

    def _copy_object(self, source: Path) -> tuple[str, int, bool]:
        before = source.lstat()
        if not stat.S_ISREG(before.st_mode) or _reparse(before):
            raise BackupError(f"Not a regular file: {source}")
        fd, tmp_name = tempfile.mkstemp(prefix=".pending-", dir=self.objects)
        tmp = Path(tmp_name)
        try:
            with os.fdopen(fd, "wb") as target, source.open("rb") as handle:
                opened = os.fstat(handle.fileno())
                # Windows stat by path and by handle may report different file
                # identities/timestamp representations for an unchanged file.
                # Compare like-for-like samples, checking identity across the
                # path and handle APIs on POSIX.
                if (
                    not stat.S_ISREG(opened.st_mode)
                    or before.st_size != opened.st_size
                    or (os.name == "posix" and _fingerprint(before) != _fingerprint(opened))
                ):
                    raise BackupError(f"Source changed during backup: {source}")
                sha, length = _stream(handle, target)
                if (
                    _fingerprint(opened) != _fingerprint(os.fstat(handle.fileno()))
                    or length != opened.st_size
                ):
                    raise BackupError(f"Source changed during backup: {source}")
                target.flush()
                os.fsync(target.fileno())
            # Compare fresh path metadata after closing the source handle so
            # Windows can report any remaining timestamp updates.
            after = source.lstat()
            if (
                _fingerprint(before) != _fingerprint(after)
                or not stat.S_ISREG(after.st_mode)
                or _reparse(after)
            ):
                raise BackupError(f"Source changed during backup: {source}")
            obj = self._object(sha)
            if _exists(obj):
                self._verify_object(sha, length)
                return sha, length, False
            os.replace(tmp, obj)
            _sync_directory(self.objects)
            return sha, length, True
        finally:
            tmp.unlink(missing_ok=True)

    def _scan(
        self, sources: Sequence[Path], excludes: Sequence[str]
    ) -> Iterator[tuple[str, Path, bool]]:
        keys: set[str] = set()
        paths: set[Path] = set()

        def walk(path: Path, label: str) -> Iterator[tuple[str, Path, bool]]:
            if any(
                fnmatch.fnmatchcase(label, glob) or fnmatch.fnmatchcase(path.name, glob)
                for glob in excludes
            ):
                return
            # Only paths that enter the snapshot must be portable.
            portable_path(label)
            key = portable_key(label)
            if key in keys:
                raise BackupError(f"Duplicate or non-portable source name: {label}")
            keys.add(key)
            info = path.lstat()
            if stat.S_ISLNK(info.st_mode) or _reparse(info):
                raise BackupError(f"Symbolic links or junctions are not supported: {path}")
            if stat.S_ISDIR(info.st_mode):
                yield label, path, True
                for child in sorted(path.iterdir(), key=lambda p: p.name):
                    yield from walk(child, f"{label}/{child.name}")
            elif stat.S_ISREG(info.st_mode):
                yield label, path, False
            else:
                raise BackupError(f"Unsupported special file: {path}")

        for source in sources:
            raw = source.expanduser().absolute()
            if raw.is_symlink() or _reparse(raw.lstat()):
                raise BackupError(f"Symbolic links or junctions are not supported: {raw}")
            resolved = raw.resolve(strict=True)
            if (
                resolved == self.store
                or self.store.is_relative_to(resolved)
                or resolved.is_relative_to(self.store)
            ):
                raise BackupError("Source overlaps QuickBackup repository.")
            if resolved in paths:
                raise BackupError(f"Duplicate source: {resolved}")
            paths.add(resolved)
            if not resolved.name:
                raise BackupError("A filesystem root cannot be a named source.")
            yield from walk(resolved, resolved.name)

    def backup(
        self,
        name: str,
        sources: Sequence[Path],
        excludes: Sequence[str] = (),
        *,
        dry_run: bool = False,
    ) -> dict:
        validate_set(name)
        if not sources:
            raise BackupError("At least one source is required.")
        with self._locked():
            entries: list[Entry] = []
            logical = files = new_objects = new_bytes = 0
            for label, source, is_dir in self._scan(sources, excludes):
                if is_dir:
                    entries.append(Entry(label, "dir"))
                else:
                    files += 1
                    if dry_run:
                        size = source.stat().st_size
                    else:
                        sha, size, created = self._copy_object(source)
                        entries.append(Entry(label, "file", size, sha))
                        new_objects += int(created)
                        new_bytes += size if created else 0
                    logical += size
            if not entries and not files:
                raise BackupError("No entries remain after exclusions.")
            result = {"set": name, "files": files, "logical_bytes": logical, "dry_run": dry_run}
            if dry_run:
                return result
            snapshot = Snapshot(name, datetime.now(timezone.utc).isoformat(), tuple(entries))
            # Validate the same format readers will consume before publication.
            data = snapshot.encode()
            Snapshot.decode(data)
            snap_path = self.snapshots / f"{snapshot.id}.json"
            if _exists(snap_path):
                raise BackupError("Snapshot ID already exists.")
            _atomic_write(snap_path, data)
            return dict(result, snapshot=snapshot.id, new_objects=new_objects, new_bytes=new_bytes)

    def _load(self, path: Path) -> Snapshot:
        if not _regular(path):
            raise BackupError(f"Invalid snapshot file: {path.name}")
        data = path.read_bytes()
        if digest(data) != path.stem:
            raise BackupError(f"Snapshot metadata checksum mismatch: {path.name}")
        return Snapshot.decode(data)

    def _all(self) -> list[Snapshot]:
        snapshots = []
        for path in self.snapshots.iterdir():
            if path.name.startswith(".pending-"):
                continue
            if path.suffix != ".json" or not HEX.fullmatch(path.stem):
                raise BackupError(f"Unexpected file in snapshot namespace: {path.name}")
            snapshots.append(self._load(path))
        return sorted(
            snapshots,
            key=lambda snap: (datetime.fromisoformat(snap.created), snap.id),
            reverse=True,
        )

    def _referenced(self, snapshots: Sequence[Snapshot]) -> dict[str, int]:
        """Collect unique object identities and reject inconsistent lengths."""
        reachable: dict[str, int] = {}
        for snap in snapshots:
            for entry in snap.entries:
                if entry.sha256 is not None:
                    previous = reachable.setdefault(entry.sha256, entry.size)
                    if previous != entry.size:
                        raise BackupError("Snapshot manifests disagree on object length.")
        return reachable

    def health(self) -> dict:
        """Read and verify every snapshot and every managed file object, once."""
        with self._locked():
            snapshots = self._all()
            reachable = self._referenced(snapshots)
            for sha, size in reachable.items():
                self._verify_object(sha, size)
            unreferenced = []
            unknown = []
            pending = []
            orphan_bytes = 0
            for path in sorted(self.objects.iterdir()):
                if path.name.startswith(".pending-"):
                    pending.append(f"objects/{path.name}")
                elif not HEX.fullmatch(path.name):
                    unknown.append(f"objects/{path.name}")
                elif path.name not in reachable:
                    orphan_bytes += self._verify_object(path.name)
                    unreferenced.append(path.name)
            pending.extend(
                f"snapshots/{path.name}"
                for path in sorted(self.snapshots.iterdir())
                if path.name.startswith(".pending-")
            )
            logical = sum(snap.bytes for snap in snapshots)
            stored = sum(reachable.values())
            return {
                "snapshots": len(snapshots),
                "sets": len({snap.name for snap in snapshots}),
                "file_versions": sum(snap.files for snap in snapshots),
                "logical_bytes": logical,
                "referenced_objects": len(reachable),
                "referenced_bytes": stored,
                "deduplicated_bytes": logical - stored,
                "unreferenced_objects": len(unreferenced),
                "unreferenced_bytes": orphan_bytes,
                "managed_object_bytes": stored + orphan_bytes,
                "pending_paths": pending,
                "unknown_paths": unknown,
            }

    def diff(self, name: str, before: str, after: str) -> dict:
        """Compare metadata by path within one snapshot set, without reading content."""
        with self._locked():
            old = self._select(name, before)
            new = self._select(name, after)
            left = {entry.path: entry for entry in old.entries}
            right = {entry.path: entry for entry in new.entries}
            added = sorted(right.keys() - left.keys())
            removed = sorted(left.keys() - right.keys())
            changed = sorted(path for path in left.keys() & right.keys() if left[path] != right[path])
            return {
                "set": name,
                "before": old.id,
                "after": new.id,
                "added": added,
                "removed": removed,
                "changed": changed,
                "unchanged": len(left.keys() & right.keys()) - len(changed),
                "logical_bytes_delta": new.bytes - old.bytes,
            }

    def _select(self, name: str, ref: str) -> Snapshot:
        validate_set(name)
        candidates = [snap for snap in self._all() if snap.name == name]
        if ref == "latest" and candidates:
            return candidates[0]
        if re.fullmatch(r"[0-9a-f]{8,64}", ref):
            matches = [snap for snap in candidates if snap.id.startswith(ref)]
            if len(matches) == 1:
                return matches[0]
            if len(matches) > 1:
                raise BackupError("Ambiguous snapshot prefix. Use the full ID.")
        raise BackupError(f"Snapshot {ref!r} not found in set {name!r}.")

    def list(self, name: str | None = None) -> list[dict]:
        if name is not None:
            validate_set(name)
        with self._locked():
            return [
                {
                    "snapshot": snap.id,
                    "set": snap.name,
                    "created": snap.created,
                    "files": snap.files,
                    "logical_bytes": snap.bytes,
                }
                for snap in self._all()
                if name is None or snap.name == name
            ]

    def inspect(self, name: str, ref: str) -> dict:
        with self._locked():
            snap = self._select(name, ref)
            return {
                "snapshot": snap.id,
                "set": snap.name,
                "created": snap.created,
                "entries": [entry.as_dict() for entry in snap.entries],
            }

    def _verify(self, snap: Snapshot) -> int:
        seen: dict[str, int] = {}
        for entry in snap.entries:
            if entry.sha256 is None:
                continue
            if entry.sha256 in seen and seen[entry.sha256] != entry.size:
                raise BackupError(f"Inconsistent object size: {entry.sha256}")
            if entry.sha256 not in seen:
                self._verify_object(entry.sha256, entry.size)
                seen[entry.sha256] = entry.size
        return len(seen)

    def verify(self, name: str, ref: str) -> dict:
        with self._locked():
            snap = self._select(name, ref)
            return {
                "snapshot": snap.id,
                "objects": self._verify(snap),
                "files": snap.files,
                "logical_bytes": snap.bytes,
            }

    def restore(
        self, name: str, ref: str, destination: Path | str, *, dry_run: bool = False
    ) -> dict:
        target = Path(destination).expanduser().absolute()
        with self._locked():
            snap = self._select(name, ref)
            if _exists(target):
                raise BackupError(f"Restore destination already exists: {target}")
            if not target.parent.is_dir():
                raise BackupError("Restore destination parent directory must exist.")
            resolved_target = target.parent.resolve() / target.name
            if resolved_target.is_relative_to(self.store):
                raise BackupError("Cannot restore into the repository namespace.")
            self._verify(snap)
            result = {
                "snapshot": snap.id,
                "destination": str(target),
                "files": snap.files,
                "logical_bytes": snap.bytes,
                "dry_run": dry_run,
            }
            if dry_run:
                return result
            # mkdir(exist_ok=False) reserves the final path without overwriting
            # even an empty existing directory. No symlinks occur in entries.
            target.mkdir(mode=0o700)
            created: list[Path] = []
            try:
                for entry in snap.entries:
                    path = target.joinpath(*portable_path(entry.path))
                    if entry.kind == "dir":
                        path.mkdir()
                        created.append(path)
                    else:
                        with path.open("xb") as handle:
                            created.append(path)
                            assert entry.sha256 is not None
                            self._verify_object(entry.sha256, entry.size, handle)
                            handle.flush()
                            os.fsync(handle.fileno())
                for entry in reversed(snap.entries):
                    if entry.kind == "dir":
                        _sync_directory(target.joinpath(*portable_path(entry.path)))
                _sync_directory(target)
                _sync_directory(target.parent)
            except BaseException:
                # Remove only paths made by this invocation; unexpected external
                # additions are left alone. The destination must be under the
                # caller's exclusive control while restore runs.
                for path in reversed(created):
                    try:
                        if path.is_dir() and not path.is_symlink():
                            path.rmdir()
                        else:
                            path.unlink(missing_ok=True)
                    except OSError:
                        pass
                try:
                    target.rmdir()
                except OSError:
                    pass
                raise
            return result

    def prune(self, name: str, keep: int, *, apply: bool = False) -> dict:
        validate_set(name)
        if keep < 1:
            raise BackupError("Keep must be at least one snapshot.")
        with self._locked():
            candidates = [snap for snap in self._all() if snap.name == name]
            removed = candidates[keep:]
            if apply:
                # Never discard the older copies if a retained snapshot fails verification.
                for snap in candidates[:keep]:
                    self._verify(snap)
                for snap in removed:
                    (self.snapshots / f"{snap.id}.json").unlink()
                _sync_directory(self.snapshots)
            return {
                "set": name,
                "keep": keep,
                "removed": [snap.id for snap in removed],
                "dry_run": not apply,
            }

    def gc(self, *, apply: bool = False) -> dict:
        with self._locked():
            # Read/verify every manifest and referenced object before deleting any.
            reachable = self._referenced(self._all())
            for sha256, size in reachable.items():
                self._verify_object(sha256, size)
            removable: list[Path] = []
            reclaimed = 0
            for path in sorted(self.objects.iterdir()):
                if not HEX.fullmatch(path.name) or path.name in reachable:
                    continue
                # Only verified objects in our namespace are eligible; arbitrary
                # filenames and corrupt/unrelated data are never deleted.
                reclaimed += self._verify_object(path.name)
                removable.append(path)
            if apply:
                for path in removable:
                    path.unlink()
                _sync_directory(self.objects)
            return {"objects": len(removable), "reclaimed_bytes": reclaimed, "dry_run": not apply}
