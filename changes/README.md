# Changes not yet in CHANGELOG.md

One file per change that users will notice: `changes/<short-name>.md`, holding one paragraph that starts with `- `, written as the lines under "Recent changes" in [CHANGELOG.md](../CHANGELOG.md) are. Two pull requests then never edit the same lines, so merging one never makes the other conflict and run its checks again.

`python tools/changelog.py check` says whether each file is one entry. `python tools/changelog.py collect` moves them under "Recent changes", newest at the top, and removes the files. It is run on a release, or by a maintainer in a pull request of its own.
