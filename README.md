**English** · [Русский](README.ru.md)

<p align="center">
  <img src="assets/quickbackup.svg" alt="QuickBackup: immutable snapshots and content-addressed storage" width="920">
</p>

<p align="center">
  <a href="https://github.com/l0s33r/QuickBackup/actions/workflows/ci.yml"><img src="https://github.com/l0s33r/QuickBackup/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <a href="https://github.com/l0s33r/QuickBackup/releases/tag/v3.0.0"><img src="https://img.shields.io/badge/release-v3.0.0-87364b?style=flat-square" alt="Release v3.0.0"></a>
  <img src="https://img.shields.io/badge/Python-3.10%2B-808088?style=flat-square" alt="Python 3.10+">
  <img src="https://img.shields.io/badge/runtime_dependencies-0-87364b?style=flat-square" alt="No runtime dependencies">
  <img src="https://img.shields.io/badge/license-GPL--3.0-808088?style=flat-square" alt="GPL-3.0">
</p>

# QuickBackup

**A local, deduplicated file backup CLI with content-addressed storage and immutable snapshots — not an archive wrapper.**

Capture immutable snapshots of files and directories, store identical file
contents only once, validate each object by SHA-256, and restore any historical
snapshot into a new directory. Built in Python with no runtime dependencies.

| Capture | Inspect | Recover | Maintain |
| :--- | :--- | :--- | :--- |
| Named snapshot sets | List / inspect historical snapshots | Verify metadata and every object before restoring | Scoped retention / explicit garbage collection |

## 01 / Quick start

Python 3.10 or newer. Install the published wheel from [GitHub Releases](https://github.com/l0s33r/QuickBackup/releases/tag/v3.0.0) (recommended in a Python virtual environment):

```shell
python -m pip install https://github.com/l0s33r/QuickBackup/releases/download/v3.0.0/quickbackup-3.0.0-py3-none-any.whl
quickbackup --version
```

No runtime dependencies; the wheel does not require a compiler or a repository checkout.

**Download and verify:** download the [wheel](https://github.com/l0s33r/QuickBackup/releases/download/v3.0.0/quickbackup-3.0.0-py3-none-any.whl), [source distribution](https://github.com/l0s33r/QuickBackup/releases/download/v3.0.0/quickbackup-3.0.0.tar.gz), and [SHA256SUMS](https://github.com/l0s33r/QuickBackup/releases/download/v3.0.0/SHA256SUMS) to one directory. Verify the files before installing:

- Linux: `sha256sum -c SHA256SUMS`
- macOS: `shasum -a 256 -c SHA256SUMS`
- Windows PowerShell: `Get-FileHash .\quickbackup-3.0.0-py3-none-any.whl -Algorithm SHA256` and compare it with the corresponding line in `SHA256SUMS`.

Then run `python -m pip install ./quickbackup-3.0.0-py3-none-any.whl`. These are Python packages, not signed native executables. The checksums verify file contents against the published manifest; they are not a cryptographic publisher signature.

For development from source instead:

```shell
git clone https://github.com/l0s33r/QuickBackup.git
cd QuickBackup
python -m pip install .
```

Pass the repository directory before the subcommand. For a real backup use a
different storage device from the source.

```bash
quickbackup --repo ./vault init
quickbackup --repo ./vault backup notes ./notes --exclude '*.tmp'
quickbackup --repo ./vault list
quickbackup --repo ./vault verify notes latest
quickbackup --repo ./vault restore notes latest ./recovered
```

The destination directory must not already exist; recovery never asks to
overwrite existing files. The directory containing it must exist.

A snapshot captures each source under its basename. For example, backup sources
`notes/` and `config.toml` restore as `recovered/notes/` and
`recovered/config.toml`. Empty directories are preserved.
Set names are lowercase letters, digits, `_` and `-`.

## 02 / Content-addressed by design

A SHA-256 digest identifies a file object independently of the file's path or
snapshot. The next backup reads the current contents, reuses verified objects
already present, and writes new objects only for new contents. Snapshot
manifests are themselves content-addressed and include the named set, UTC
timestamp, portable paths and object sizes.

```mermaid
flowchart LR
  A["Sources"] --> B["Streaming SHA-256"]
  B --> C{"Object exists?"}
  C -->|"yes · verify"| D["Reuse"]
  C -->|"no · flush + atomic rename"| E["Immutable object"]
  D --> F["Canonical manifest"]
  E --> F
  F -->|"atomic publication"| G["Snapshot ID"]
  G --> H["Verify + restore"]
```

```text
vault/
└── .quickbackup/
    ├── format.json       repository format/version
    ├── objects/
    │   └── <sha256>      raw content, stored once
    └── snapshots/
        └── <sha256>.json canonical versioned manifest
```

A manifest is the commit point: objects are written first, the snapshot becomes
visible last. Failed captures leave no published snapshot, though unreferenced
objects can remain until garbage collection. No database is needed. The format
is documented in [docs/FORMAT.md](docs/FORMAT.md).

## 03 / Commands

All commands accept `--repo PATH` and optional `--json` before the subcommand.
JSON success and failure responses are intended for scripts. Exit status is
0 for success, 1 for operation errors, 2 for invalid arguments, 130 on SIGINT.

| Command | Purpose |
| :--- | :--- |
| `init` | Initialize a new repository namespace without taking over an existing one |
| `backup SET SOURCES...` | Create one immutable snapshot, deduplicated by content |
| `backup SET SOURCES... --dry-run` | Traverse sources and report planned logical size; no content or manifest writes |
| `list [SET]` | Display snapshots, newest first |
| `inspect SET REF` | Inspect a snapshot's paths, kinds, sizes and object IDs |
| `verify SET REF` | Validate manifest identity, schema and referenced objects |
| `restore SET REF DEST` | Restore directory/file contents into a **new** destination |
| `restore SET REF DEST --dry-run` | Verify the selected snapshot and plan recovery |
| `prune SET --keep N [--apply]` | Preview/apply removal of older manifests in exactly one set |
| `gc [--apply]` | Preview/apply deletion of verified unreachable objects |

`REF` is a complete snapshot ID, an unambiguous 8+ character hexadecimal prefix,
or `latest` within the given set. Backups may repeat `--exclude GLOB` to exclude
matching basenames or slash-separated relative snapshot paths. For example,
on Linux, `--exclude '*.log'` skips `build:debug.log` before QuickBackup checks
whether its name is portable. Without the exclusion, the colon stops the backup.

### Retention is intentionally two-stage

```bash
# Preview retention (does not delete anything).
quickbackup --repo ./vault prune notes --keep 7

# Apply only after reviewing the plan.
quickbackup --repo ./vault prune notes --keep 7 --apply

# Preview physical storage reclamation; then apply if desired.
quickbackup --repo ./vault gc
quickbackup --repo ./vault gc --apply
```

Pruning validates retained snapshots before removing older manifests and never
deletes outside its named set. Garbage collection reads all surviving manifests,
validates **all** reachable objects, and checks candidate content hashes before
removing them. Shared objects remain reachable across sets; unrelated files in
the repository root are unaffected. Unknown filenames in the object store
are not reclaimed. Pruning always keeps at least one snapshot.

### Example: deduplication in practice

The following is a real local capture of two files with equal 5-byte contents;
the second capture reuses the same object. Snapshot IDs are content hashes of
the actual manifests and therefore depend on timestamps. Use `--json` for machine-readable results.

```text
$ quickbackup --repo vault backup demo a.txt b.txt
QUICKBACKUP / BACKUP
  set              demo
  files            2
  logical_bytes    10
  dry_run          False
  snapshot         ca2b39fbbebb3f5d0f80344d1f8d0fefde8965875722fca00dcd1b4ea1538e09
  new_objects      1
  new_bytes        5

$ quickbackup --repo vault backup demo a.txt b.txt
QUICKBACKUP / BACKUP
  set              demo
  files            2
  logical_bytes    10
  dry_run          False
  snapshot         26f4fbdb880b9e66db22494a39eee2cddcbe992c44a06f35b2de2e28f02dcbc6
  new_objects      0
  new_bytes        0
```

## 04 / Failure model

- Object and manifest writes use temporary files, flush, file `fsync` and atomic
  rename; repository directories are synchronized on POSIX. Network filesystems
  and hardware power-loss guarantees depend on their implementation.
- A repository-wide exclusive lock serializes cooperating processes, including
  reading snapshots during pruning/GC. A killed process may leave a lock and
  `.pending-*` files. See [recovery guidance](docs/FORMAT.md#recovering-after-interruption).
- Missing objects, corrupted content, malformed metadata, traversal paths,
  case-colliding paths, unsafe Windows names and symlinks/junctions are rejected.
- Restore verifies before any destination is created, verifies bytes again
  during copying and cleans up paths it created on caught failures. A hard kill
  may leave a partial destination: do not use it; restore again into a fresh path.
- Files are checked for detectable changes while copying. This is not a
  filesystem-level point-in-time snapshot; stop writers for coherent application
  or database backups.
- Content and metadata are not encrypted or authenticated against a malicious
  actor who can rewrite the entire repository. Access controls must protect it.
- This format restores contents and directories, not timestamps, ACLs,
  ownership, executable bits, links or special files. It does not chunk large
  files, compress objects, synchronize remotely or provide cloud redundancy.
  Store a verified independent copy to protect against drive failure.

The repository and source trees are assumed to be under the user's exclusive
control. Do not back up untrusted live trees or restore into a directory whose
parent is writable by an adversary.

## 05 / Engineering & tests

```text
src/quickbackup/
├── model.py         canonical schema and portable path invariants
├── repository.py    streaming object I/O, locking and snapshot lifecycle
└── cli.py           command parsing, human and JSON output

tests/
├── test_cli.py      subprocess-level workflow
└── test_repository.py
```

```bash
python -m pip install -e ".[dev]"
python -m ruff check src tests main.py
python -m unittest discover -s tests -v
```

CI checks Linux, Windows and macOS on Python 3.10 and 3.13. The tests cover
backup/restore round trips, object reuse, corruption, unsafe paths, failed
publication, source changes, lock handling, scoped retention and garbage
collection. Platform-specific symlink/FIFO checks may be skipped where unavailable.

## 06 / Migration from v2

QuickBackup 3 is a clean format and CLI migration. Version 2 wrote independent
ZIP/TAR archives and matching JSON checksum manifests; those are **not** modified,
automatically imported, or deleted by version 3. Verify and extract trusted
legacy archives using the v2 tag or standard archive tooling, then capture the
extracted directories using the new repository. Existing backup roots can
contain legacy archives alongside the managed `.quickbackup/` namespace.

[Changelog](CHANGELOG.md) · [Repository format](docs/FORMAT.md) · [GPL-3.0](LICENSE)
