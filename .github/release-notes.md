# QuickBackup 3.0.1

Fixed [#2](https://github.com/l0s33r/QuickBackup/issues/2): excluded files and directories with non-portable names no longer abort a backup or dry-run. Included non-portable paths remain rejected; existing v3 repositories and snapshots remain compatible.

**Install:** Python 3.10+, `python -m pip install quickbackup-3.0.1-py3-none-any.whl`. No runtime dependencies.

Assets are a universal Python wheel, source distribution and SHA-256 checksums. Before publication the exact packages are independently verified and clean-installed on Linux, macOS and Windows. No native executable or code-signing claim. See the repository README and CHANGELOG.
