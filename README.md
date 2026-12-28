# QuickBackup

[![CI](https://github.com/l0s33r/QuickBackup/actions/workflows/ci.yml/badge.svg)](https://github.com/l0s33r/QuickBackup/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.10%2B-blue)
![Version](https://img.shields.io/github/v/tag/l0s33r/QuickBackup?label=version&sort=semver)
![License](https://img.shields.io/badge/license-GPL--3.0-green)

A simple, predictable utility for backing up files and directories into
ZIP or TAR archives. No dependencies or surprises: one command creates one
archive and a checksum manifest.

```
quickbackup ~/Documents ~/Projects/api -d /mnt/backups --exclude '*.tmp' --keep 14
```

## Features

- **Correct recursive backups** of directories, including empty folders;
- ZIP, TAR, `tar.gz`, `tar.xz` (choose your compression);
- **atomic writes**: archives are written to a temporary file and renamed only
  when complete, so interruptions do not leave half-written archives;
- a manifest, `<archive>.manifest.json`, containing the size, SHA-256 checksum,
  file count, source size, and list of skipped objects;
- `--verify` — reread the archive and compare against the manifest;
- `--exclude` — glob exclusions (repeatable);
- `--keep N` — keep only the N latest archives;
- `--dry-run` — preview the plan without writing anything;
- `--json` — machine-readable output for cron and monitoring;
- interactive mode when started without arguments;
- clear exit codes and graceful handling of `Ctrl+C`.

## Installation

Python 3.10+ is required.

```bash
git clone https://github.com/l0s33r/QuickBackup.git
cd QuickBackup
python3 -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -e .
```

Or run without installing:

```bash
python main.py --help
python -m quickbackup --help     # from the repository root
```

## Usage

### One directory

```bash
quickbackup ~/Documents -d ~/Backups
```

Result:

```
Backups/2026-10-23/12-05-31.zip
Backups/2026-10-23/12-05-31.zip.manifest.json
```

### Multiple sources, exclusions and retention

```bash
quickbackup ~/work/site ~/work/api \
  -d /mnt/backups \
  --format tar.gz \
  --exclude '*.log' --exclude 'node_modules' --exclude '.git' \
  --comment nightly \
  --keep 14 \
  --verify
```

Each source appears in the archive under its own name: `site/...`, `api/...`.

### Automation (cron)

```cron
0 3 * * * /usr/local/bin/quickbackup /srv/app -d /mnt/backups --format tar.gz \
  --exclude '*.log' --keep 30 --verify --json >> /var/log/quickbackup.jsonl 2>&1
```

Example JSON:

```json
{"status":"ok","archive":"/mnt/backups/2026-10-23/03-00-01.tar.gz","format":"tar.gz",
 "files":1842,"source_bytes":73400320,"archive_bytes":18350080,"sha256":"…",
 "duration_seconds":2.413,"skipped":3,"pruned":["…"],"saved_percent":75.0}
```

### Interactive mode

```bash
quickbackup
```

Browse directories, select files and folders, remove items from the selection,
and choose a format and comment. The workflow remains the same as in 1.x,
but without recursive menus and with correct directory archives.

## Options

| Option | Description |
| --- | --- |
| `SOURCES...` | Files and directories to archive |
| `-d, --dest DIR` | Archive destination (default `~/Backups`) |
| `-f, --format FMT` | `zip` (default), `tar`, `tar.gz`, `tgz`, `tar.xz`, `txz` |
| `-n, --name NAME` | Archive name without extension |
| `-c, --comment TEXT` | Comment appended to the name |
| `-x, --exclude GLOB` | Exclude paths (repeatable) |
| `--follow-symlinks` | Follow symbolic links, with loop protection |
| `--dry-run` | Show what would be archived |
| `--verify` | Verify the archive after creation |
| `--keep N` | Keep the N newest archives in `--dest` |
| `--json` | Output the result as JSON |
| `-q, --quiet` | Suppress stderr logging |
| `--log FILE` | Log to a file (1 MB × 3 rotation) |
| `--version` | Version |

Exit codes: `0` — success, `1` — error, `2` — invalid arguments, `130` — interrupted.

## How it works

```mermaid
flowchart TD
    S["Sources: files and directories"] --> W["Single traversal: entries, size, skipped"]
    W --> G{"Destination inside source?"}
    G -->|"yes"| E["Error: backup does not start"]
    G -->|"no"| P["Write .part: ZIP/TAR with format and exclusions"]
    P --> M["SHA-256 + manifest.json alongside archive"]
    M --> V{"--verify?"}
    V -->|"yes"| RV["Reread archive and compare against manifest"]
    V -->|"no"| R["Atomically rename .part into final archive"]
    RV --> R
    R --> K{"--keep N?"}
    K -->|"yes"| PR["Delete oldest archives and manifests"]
    K -->|"no"| Done["Done: archive + manifest; JSON for cron with --json"]
    PR --> Done
```

1. Sources are traversed **once**; the entry list and total size are captured before
   archive creation.
2. The destination is checked to ensure it is not inside a source directory
   (otherwise the backup would start incorporating itself).
3. The archive is written to a temporary `.name.part` file.
4. The SHA-256 checksum is calculated and the manifest generated.
5. With `--verify`, the archive is reread and checked against the manifest.
6. The temporary file is atomically renamed to its final name, with the manifest alongside it.
7. With `--keep`, the oldest archives and their manifests are deleted.

Symbolic links are skipped by default (recorded in `skipped`), as are special
files (sockets, FIFOs). Use `--follow-symlinks` to change the link behavior.

## Restoration

There is no separate `restore` command yet: archives are ordinary ZIP/TAR files,
so any archive utility can restore them. Recommended procedure:

1. Verify the archive against the manifest: the SHA-256 value in
   `<archive>.manifest.json` must match the file's actual hash
   (`sha256sum archive` on Linux/macOS, `Get-FileHash` in PowerShell).
2. Inspect contents before extracting (`tar -tf` for tar formats,
   `unzip -l` for ZIP). Only extract trusted archives into a separate directory;
   each source is stored under its own name.
3. Extract with `tar -xf archive.tar.gz -C target-directory` or
   `unzip archive.zip -d target-directory`.

### Limitations and roadmap (not implemented)

- A `restore` command with manifest verification and path traversal protection,
  and `list`/`info` commands for manifests in the destination, are planned but
  not currently available.
- Archives have no built-in encryption. To encrypt at rest, wrap the completed
  archive with an external tool (such as `age`) in the cron script.
- Backups are always full (no incremental backups or deduplication):
  predictable sizing and simple retention at the cost of destination storage.

## Changes since 1.x

- Directory archives now contain their actual files (1.x ZIP archives contained
  only empty directory entries);
- the destination directory cannot be included in its own archive;
- added CLI, dry-run, verification, manifests, retention and JSON output;
- atomic writes instead of writing directly to the destination file;
- accurate size calculations (previously the inode size was used for directories);
- interactive mode is preserved.

Archives are compatible with standard ZIP/TAR and can be opened with any
archive utility.

## Development

```bash
pip install -e '.[dev]'
pytest
ruff check src tests main.py
```

The full suite passes in CI (Ubuntu). On Windows without symbolic link creation
privileges, two symlink tests fail during setup with `WinError 1314`: this is
an environment limitation, not a code failure (the remaining tests pass).

Structure:

```
src/quickbackup/
├── archive.py      # traverse sources and write ZIP/TAR
├── manifest.py     # manifest, SHA-256, verification
├── retention.py    # archive retention
├── interactive.py  # interactive mode
└── cli.py          # arguments and main workflow
tests/              # pytest: archives, manifests, retention, CLI, wizard
```

## License

[GPL-3.0](LICENSE).
