# Changelog

## 3.1.0

### Added
- Full repository `health` verification and deduplication/storage statistics.
- Snapshot `diff` with added, removed and changed paths and size delta.
- Self-contained `demo` command tests synthetic capture, comparison, verification and recovery.
- Isolated pipx installation from project source, with published wheels documented separately.

### Improved
- Synchronize nested restore directories on POSIX before reporting successful recovery.
- Release and CI smoke tests exercise the installed CLI rather than only importing it.
- Existing v3 manifests and repositories remain compatible; storage format is unchanged.

## 3.0.1

### Fixed
- Apply exclusion globs before portable-path validation so excluded POSIX files and
  directories with non-portable names no longer abort backups or dry-runs ([#2](https://github.com/l0s33r/QuickBackup/issues/2)).
- Included unsafe names remain rejected; snapshot format and restore safeguards are unchanged.

## 3.0.0

### Changed
- Rebuilt around a content-addressed, versioned local repository rather than full archives.
- Introduced named immutable snapshots, whole-file deduplication, first-class inspection,
  integrity verification, recovery into a fresh destination, and scoped two-stage retention.
- Added portable path validation, strict snapshot identity checks, exclusive repository
  locking, atomic object/manifest publication, and optional structured CLI output.
- Added an independent test suite and a Python/OS CI matrix.
- Kept runtime dependencies at zero.

### Migration

This is a breaking CLI and storage-format release. The v2 ZIP/TAR archives and checksum
manifests remain standard files that v3 does not modify. Restore trusted old archives
with v2 or native archive tooling, then capture the restored data with v3.

## 2.0.0 and earlier

See the [v2.0.0 tag](https://github.com/l0s33r/QuickBackup/tree/v2.0.0) for the previous
archive-based implementation and its release notes.
