# Archived release provenance

Use the [project DOI](https://doi.org/10.5281/zenodo.24954553) for general references and the [version DOI](https://doi.org/10.5281/zenodo.24954554) when citing this source snapshot.

| Field | Value |
| --- | --- |
| Version DOI | [10.5281/zenodo.24954554](https://doi.org/10.5281/zenodo.24954554) |
| GitHub tag | [`benchmark-v1.10`](https://github.com/agentic-datacenter/agentic-datacenter/releases/tag/benchmark-v1.10) |
| Source commit | [`a15d45c888bcdee5cbd4f29723b971aec07fc9d0`](https://github.com/agentic-datacenter/agentic-datacenter/commit/a15d45c888bcdee5cbd4f29723b971aec07fc9d0) |
| License | BUSL-1.1 for the repository software, with separate terms where stated in the archive. See the license and notices at the source commit for scope. |

## Verify a file

In a clone of this repository, resolve the published tag and compare the result to the full source commit above. Set `artifact_path` to a repository-relative file path, then compute the SHA-256 of the raw Git blob. Use the same algorithm on the extracted file from the Zenodo archive or third-party package. Hash the files directly, without normalizing line endings or reformatting them.

```bash
set -o pipefail
git rev-parse 'refs/tags/benchmark-v1.10^{commit}'
artifact_path=LICENSE  # Replace with the file to verify.
git show "a15d45c888bcdee5cbd4f29723b971aec07fc9d0:$artifact_path" | sha256sum
```

## Document attribution

For each relevant match, record the version DOI, source commit and path, downstream package and version or commit and path, date observed, and hashes for both files. Preserve the original bytes and applicable notices. For changed files, record the diff and identify which portions match. Matching bytes establish file identity. Record license and attribution observations separately, with links to the relevant notices and package metadata.

## Reference file digests

SHA-256 of the raw Git blobs at the source commit. This list covers the reference files below.

```text
cc47f0e8b60011363320e0b5a913b64233d755f647625cf532be38fa41311234  LICENSE
ae8e5ce581b8f952c6b65f9e308fa86fe2d78cf5d83943ba82e0d36cef4c7702  README.md
```
