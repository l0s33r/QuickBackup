# QuickBackup 3.0.0

Content-addressed snapshots, whole-file deduplication, manifest/object verification, guarded restore, and explicit retention and garbage collection. This release is a breaking CLI and storage-format migration from v2; restore trusted old ZIP/TAR archives through v2 or native tools before taking fresh v3 snapshots.

**Install:** Python 3.10+, `python -m pip install quickbackup-3.0.0-py3-none-any.whl`. No runtime dependencies.

Assets are a universal Python wheel, source distribution and SHA-256 checksums. Before publication the exact packages are independently verified and clean-installed on Linux, macOS and Windows. No native executable or code-signing claim. See the repository README and CHANGELOG.
