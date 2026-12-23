# Release engineering

Releases are tag-driven. A tag builds the sdist and wheel from the tagged
commit, tests them, signs provenance for the artifact bytes with GitHub's OIDC
identity, and creates a GitHub release. Nothing is published to PyPI by this
workflow.

## Version and tag

The project version in `pyproject.toml` is the source of truth. The release tag
is `vX.Y.Z` and must match that version; the workflow fails before creating a
release when it does not.

```sh
# after the release commit is on main and the tree is clean
git tag -a v0.1.0 -m "ATWINtology 0.1.0"
git push origin v0.1.0
```

For an existing tag, use **Actions → release → Run workflow** and enter the tag.
The manual path checks out the tag, not the branch tip.

## What the workflow does

`.github/workflows/release.yml`:

1. checks out the tag with full history (`fetch-depth: 0`);
2. installs the exact `uv.lock` environment (`uv sync --frozen --extra mcp
   --extra dev`);
3. runs the full test suite;
4. builds the sdist and wheel with `uv build`;
5. checks that the tag matches the package version;
6. creates build-provenance attestations for every file in `dist/` with
   `actions/attest-build-provenance` (pinned by SHA; Sigstore-backed, GitHub
   OIDC identity);
7. creates the GitHub release and attaches the artifacts; and
8. verifies the attestation with `gh attestation verify`;

The job needs `contents: write` to create the release and `id-token: write` +
`attestations: write` to produce the provenance. It uses the repository's
`GITHUB_TOKEN`; no long-lived signing key is stored.

## Verify a downloaded artifact

```sh
gh release download v0.1.0 --repo oldpengwin/ATWINtology --pattern '*.whl'
gh attestation verify atwintology-0.1.0-py3-none-any.whl \
  --repo oldpengwin/ATWINtology
```

The attestation binds the artifact digest to the workflow, commit, and
repository identity. It is a signed provenance statement, not a detached GPG
signature on the file and not a guarantee that the code is correct. A local key
can sign the same bytes without the release identity; verify against the
repository rather than copying a signature around.

## Gates before a tag

The same checks that gate `main` must pass before a release:

- the Python matrix and browser smoke;
- the full suite with the MCP extra, including the stdio handshake;
- ruff, mypy, and bandit (`uv run --extra mcp --extra dev ...`);
- `uv lock --check` and the export-based `pip-audit` CVE scan;
- the Hypothesis properties.

`main` is protected by required status checks from the CI workflow. Do not
release from a failed or bypassed run.

## Dependency and action hygiene

- `uv.lock` is committed and every uv-based install uses `--frozen`.
- The pip CI jobs use the hash-pinned `requirements-ci.txt`.
- GitHub Actions are pinned by commit SHA, not a moving tag.
- Dependabot proposes weekly updates for uv, GitHub Actions, and the browser
  test tooling.
- The dependency CVE gate audits an export of the exact locked dependencies and
  excludes the local editable project rather than trying to look it up on PyPI.
- An accepted CVE exception needs the advisory id, the reachable dependency
  path, the owner, and the condition that removes the exception.
