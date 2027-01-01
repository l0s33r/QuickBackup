# QuickBackup 3.1.0

- Verify the entire vault, including unreachable managed objects, with `health`.
- Compare snapshot paths and logical size with `diff`.
- Run `quickbackup demo` to exercise a real isolated backup/verify/restore workflow.
- Fix excluded non-portable names ([#2](https://github.com/l0s33r/QuickBackup/issues/2)), carried forward from the unreleased 3.0.1 source.
- Improve nested restore directory synchronization on POSIX.

Existing v3 repositories and snapshots remain compatible. No runtime dependencies. Python 3.10+.

Download the wheel and SHA-256 manifest, verify the hash, then run `pipx install ./quickbackup-3.1.0-py3-none-any.whl` (or use pip in a virtual environment). Assets are universal wheels and source distributions. They undergo independent clean installation and end-to-end verification on Linux, macOS and Windows before publication. No native signing claim. See README and CHANGELOG.
