# Release engineering

Releases are tag-driven. A tag builds the sdist and wheel from the tagged
commit, tests them, signs provenance for the artifact bytes with GitHub's OIDC
identity, and creates a GitHub release. Nothing is published to PyPI by this
workflow.

## Semantic versioning

ATWINtology follows [Semantic Versioning](https://semver.org/) as
`MAJOR.MINOR.PATCH`. The documented public surface is:

- CLI: command names, flags, output fields, and exit codes.
- HTTP API: routes, methods, request and response fields, status codes, and
  error labels.
- MCP: tool names, input schemas, and result shapes.
- Agent contract: lane names, language-mesh act kinds and rules, sync-gate
  defaults, and credential formats.
- Store: the schema version and its supported upgrade path.

| Change | Version bump |
| --- | --- |
| Incompatible change to a public surface: rename or remove it, change its meaning, or change a default, ordering, threshold, limit, status code, error label, or required migration | MAJOR once `MAJOR >= 1`; MINOR while `MAJOR == 0` |
| Backward-compatible addition: a new command, flag, route, MCP tool, optional field, or capability | MINOR |
| Deprecation announcement; the surface still works | MINOR |
| Backward-compatible fix | PATCH |
| Security fix | PATCH, unless it requires a breaking change; then the breaking rule applies |
| Documentation, CI, or packaging only | PATCH, or included in the next release |

A **behavioral change** is one an existing caller can observe from the same
documented input without a signature change. If an existing caller could rely
on the old behavior, treat it as breaking and mark it. When in doubt, treat it
as breaking.

While the major version is 0, the API is not frozen: incompatible changes are
released in a MINOR bump and marked **Breaking**. A PATCH release is never
intentionally incompatible. Starting at 1.0.0, an incompatible change requires a
MAJOR bump. Additive and deprecation changes still increment MINOR.

## Deprecation window

A public surface may be deprecated in one release and removed only after the
window below. A release that introduces a deprecation must:

1. list it in `CHANGELOG.md` under **Deprecated**, naming the replacement, the
   migration, and the first MINOR release that carries the deprecation;
2. mark it in the reference docs; and
3. emit a warning where the surface has a warning channel, without failing the
   call.

The deprecation window is **at least two consecutive MINOR releases and at least
90 days** from the release that first documents the deprecation, whichever is
longer. The deprecated surface stays functional with its documented behavior for
the whole window. Removal requires a later release: a MAJOR after 1.0, or a
MINOR marked **Breaking** while the major version is 0. A release cannot both
announce and remove the same surface.

A security or data-loss fix may require an earlier change, including removal.
The changelog must state why under **Security**, and the change still follows
the semver bump rules. That is an explicit exception to the window, not a silent
removal.

## Changelog

`CHANGELOG.md` is the canonical human-readable release record. It follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and this project's
SemVer policy.

- The top section is `## [Unreleased]`. Group entries under **Added**,
  **Changed**, **Deprecated**, **Removed**, **Fixed**, and **Security**; include
  only the headings that have entries.
- Each release uses `## [X.Y.Z] - YYYY-MM-DD` in reverse chronological order.
  The date is the UTC date of the release commit. The 0.1.0 section predates
  this format; its heading and grouping are retained as published.
- Entries describe the user-observable change, not an internal refactor. Link
  the issue or pull request where useful.
- An incompatible or observable behavior change starts with `**Breaking:**` and
  says what a caller must do. If it follows a deprecation, link that
  deprecation.
- Deprecations and removals name the replacement and the migration path.
- Move entries from **Unreleased** into the release section in the release
  commit. Do not rewrite a published entry; correct a factual error in the next
  release. A formatting normalization or policy note may be added without
  changing the recorded claim.

The tag workflow validates the tag/version match and tests, not the changelog
section. Adding the section is a release-operator step and a review criterion.

## Tags and releases

A release is one version, one tag, and one changelog section, published as a
GitHub Release with the built sdist, wheel, and SBOM:

- the version in `pyproject.toml` is `X.Y.Z`;
- the annotated tag is `vX.Y.Z` and points at the release commit, which contains
  the version bump and the `CHANGELOG.md` section for `X.Y.Z`; and
- the GitHub Release is created from that tag by the release workflow.

GitHub's generated release notes are a convenience; the `CHANGELOG.md` section
remains the canonical release record.

The project version in `pyproject.toml` is the source of truth. The release tag
must match it; the workflow fails before creating a release when it does not.

```sh
# after the release commit is on main and the tree is clean
git tag -a v0.4.0 -m "ATWINtology 0.4.0"
git push origin v0.4.0
```

For an existing tag, use **Actions → release → Run workflow** and enter the tag.
The manual path checks out the tag, not the branch tip.

Published tags are protected by the active repository ruleset
`protect-release-tags` (id 30364592), which targets `refs/tags/v*`, denies
deletion and non-fast-forward updates, and has no bypass actors. Do not move,
delete, or retag a released version; if a release is wrong, publish a new PATCH
(or the appropriate higher) release.

`v0.1.0` (2026-12-23) was the first attested release: its sdist and wheel are
attached to the GitHub Release with build-provenance attestations. The SBOM
generation step was added after that publication.

`v0.1.1` (2026-12-23) is the first release with the syft SPDX SBOM, the 70%
coverage gate, the CodeQL/npm-audit/Atheris gates, and the
`protect-release-tags` ruleset.

`v0.2.0` (2026-12-24) is the first release with the RDF/OWL/SHACL semantic
layer, the on-demand materialized A-Box, explicit human approval with validation
receipts, the schema v5 migration and the Semantics view.

`v0.3.0` (2026-12-24) makes the semantic layer an optional extra, makes current
mode the default governance while keeping human approval available, and adds MCP
write mode, handoff/resume, taxonomy overlay and schema v6.

`v0.4.0` (2026-12-24) adds the term-contention cooldown with a lead-lane break,
mid-session delta and Stop-harvest hook entry points, current-mode clarification
resolution/expiry, branch workspaces with explicit definition merge, the
`atwin_resolve` and `atwin_clarifications` MCP tools, and schema v7.

## What the workflow does

`.github/workflows/release.yml`:

1. checks out the tag with full history (`fetch-depth: 0`);
2. installs the exact `uv.lock` environment (`uv sync --frozen --extra mcp
   --extra semantics --extra dev`);
3. runs the full test suite;
4. builds the sdist and wheel with `uv build`;
5. checks that the tag matches the package version;
6. generates an SPDX JSON SBOM with syft via `anchore/sbom-action` v0.24.4 at
   `dist/atwintology.spdx.json`;
7. creates build-provenance attestations for every file in `dist/` (including
   the SBOM) with `actions/attest-build-provenance` (pinned by SHA;
   Sigstore-backed, GitHub OIDC identity);
8. creates the GitHub release and attaches the artifacts; and
9. verifies the attestation with `gh attestation verify`;

The job needs `contents: write` to create the release and `id-token: write` +
`attestations: write` to produce the provenance. It uses the repository's
`GITHUB_TOKEN`; no long-lived signing key is stored.

## Verify a downloaded artifact

```sh
gh release download v0.4.0 --repo oldpengwin/ATWINtology --pattern '*.whl'
gh attestation verify atwintology-0.4.0-py3-none-any.whl \
  --repo oldpengwin/ATWINtology

gh release download v0.4.0 --repo oldpengwin/ATWINtology --pattern '*.spdx.json'
gh attestation verify atwintology.spdx.json \
  --repo oldpengwin/ATWINtology
```

The attestation binds the artifact digest to the workflow, commit, and
repository identity. It is a signed provenance statement, not a detached GPG
signature on the file and not a guarantee that the code is correct. A local key
can sign the same bytes without the release identity; verify against the
repository rather than copying a signature around. The SBOM is attested with the
other artifacts.

## Gates before a tag

`main`'s branch protection requires sixteen CI contexts:

| Context | Workflow | Gate |
| --- | --- | --- |
| `python (3.10)` | `ci.yml` | full pytest suite |
| `python (3.11)` | `ci.yml` | full pytest suite |
| `python (3.12)` | `ci.yml` | full pytest suite |
| `python (3.13)` | `ci.yml` | full pytest suite |
| `core` | `ci.yml` | core suite with the semantic and MCP extras absent |
| `browser` | `ci.yml` | Playwright and axe-core smoke suite |
| `npm-audit (tests/ui)` | `ci.yml` | `npm audit --audit-level=high` |
| `npm-audit (integrations/dsh-atwintology)` | `ci.yml` | `npm audit --audit-level=high` |
| `mcp` | `ci.yml` | full suite with the MCP and semantics extras (including the stdio handshake) and the coverage floor |
| `static` | `ci.yml` | ruff, mypy, and bandit |
| `security` | `ci.yml` | `uv lock --check` and the export-based `pip-audit` CVE scan |
| `fuzz` | `ci.yml` | the Hypothesis properties |
| `atheris (tokenize)` | `atheris.yml` | 60-second Atheris fuzz target |
| `atheris (api)` | `atheris.yml` | 60-second Atheris fuzz target |
| `Analyze (python)` | `codeql.yml` | CodeQL analysis |
| `Analyze (javascript-typescript)` | `codeql.yml` | CodeQL analysis |

The `mcp` context runs the suite under `pytest-cov`:

```sh
uv run --extra mcp --extra semantics --extra dev pytest -q --cov=atwintology \
  --cov-report=term-missing --cov-fail-under=70
```

`pyproject.toml` also sets `[tool.coverage.report] fail_under = 70`.

Atheris is a separate workflow with two matrix fuzz targets, `tokenize` and
`api`, each running for 60 seconds on a pinned dependency set. CodeQL is a
separate workflow that analyzes Python and JavaScript/TypeScript. Neither is a
job in `ci.yml`.

Required checks are strict (the branch must be current), and the protection rule
disallows force pushes and deletions. Administrator enforcement is enabled, so
a failing required check blocks direct pushes and merges for maintainers too;
changing the protection itself still requires repository administration. Do not
release from a failed or bypassed run.

The release workflow re-runs the test suite on the tagged commit, then builds,
generates the SBOM, and attests. It does not re-run the other required contexts
(static, security, fuzz, coverage, npm-audit, Atheris, or CodeQL); those gate
the commit on `main` before the tag is cut.

## Dependency and action hygiene

- `uv.lock` is committed and every uv-based install uses `--frozen`.
- The pip CI jobs use the hash-pinned `requirements-ci.txt` with
  `--require-hashes`.
- GitHub Actions are pinned by commit SHA, not a moving tag.
- Dependabot proposes weekly updates for uv, GitHub Actions, and the browser
  test tooling.
- The dependency CVE gate audits an export of the exact locked dependencies and
  excludes the local editable project rather than trying to look it up on PyPI.
- An accepted CVE exception needs the advisory id, the reachable dependency
  path, the owner, and the condition that removes the exception.
