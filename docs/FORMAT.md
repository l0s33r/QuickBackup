# QuickBackup repository format v1

QuickBackup 3.x uses one explicit managed namespace, `.quickbackup/`, under a
user-provided repository root. No scanning or deletion takes place elsewhere
in the root. The format marker is exactly the byte string below followed by LF.

```json
{"format":"quickbackup","version":1}
```

## Object identity

An object is the raw bytes of one regular file. Its filename is the lowercase
hex SHA-256 of those bytes, exactly 64 hexadecimal characters. A changed
file creates a new object (whole-file granularity); identical files in any set
share one object. Before reuse the existing content is rehashed and length
checked. Objects are immutable from QuickBackup's perspective.

## Snapshot identity

A snapshot is one canonical UTF-8 JSON document, serialized using ASCII escapes,
sorted object keys, no whitespace between tokens and a trailing LF. Its filename
is the hexadecimal SHA-256 of the document (plus `.json`). Every manifest is
validated against its filename and decoded schema before use.

Fields:

| Key | Type | Requirement |
| :--- | :--- | :--- |
| version | integer | exactly 1 |
| set | string | managed set name, lowercase [a-z0-9_-], 1–64 characters, begins with alphanumeric |
| created | string | ISO-8601 timestamp with explicit timezone offset (writer uses UTC) |
| entries | array | non-empty, parent directories before children |

Directory entries contain exactly `kind` ("dir") and `path`. File entries
contain exactly `kind` ("file"), `path`, `size` (non-negative integer byte length)
and `sha256` (object identity). Paths are relative slash-separated name
components. Paths cannot be empty, absolute, traversal-like, case-fold or
Unicode-normalization colliding, or contain Windows-invalid/reserved names.
Each child must have a previously declared directory parent.

## Commit and cleanup order

1. Acquire exclusive local repository lock.
2. Stream source bytes through a temporary object file and hash them. Verify
   source size, inode and detectable modification state before/after reading.
3. Synchronize the object and publish via atomic rename; verify already present
   object contents before reusing them.
4. Write, synchronize and atomically rename the validated manifest. Only then
   does the snapshot appear in the list.
5. Release lock. Prune deletes only named-set manifests, after validating all
   retained ones. GC separately validates every live manifest and referenced
   object, then verifies and removes only unreachable objects. Unexpected files in the snapshot namespace cause a fail-closed error.
6. On POSIX synchronize directories when publishing/removing files. Actual
   persistence during power loss depends on filesystem and device behavior.

## Recovering after interruption

Ordinary errors and Ctrl+C release the lock in a finally block. Hard termination
may leave `.quickbackup/lock` with a process ID and `.pending-*` temporary files.
Before manual recovery, verify **no QuickBackup operation is active on that
repository**. Never delete a lock to make concurrent writers proceed. If no
process is active, remove the stale lock and abandoned `.pending-*` files
inside the managed object/snapshot directories. Do not remove other files.
Then run `list`, `verify` on important snapshots, and `gc` in preview mode.
Only apply GC after reviewing the plan.

A failure during a restore may leave a partially restored directory following
hard termination. Do not trust its contents; perform a new restore into a
different path and compare. Never point restore at the incomplete directory
(which will be rejected).

The format provides accidental-corruption detection, not authentication:
an attacker able to replace both data and manifests can create valid new
hashes. Keep the repository and restore destinations under trusted local
control, and keep independent offline copies.
