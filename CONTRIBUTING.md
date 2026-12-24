# Contributing

ATWINtology is a local-first tool. Keep changes small, testable, and free of
unrequested network behavior.

## Development setup

The project uses uv. The MCP and development extras are separate from the
runtime dependency (numpy + SQLite):

```sh
uv sync --extra mcp --extra semantics --extra dev
uv run --extra mcp --extra semantics --extra dev pytest -q
```

The pip path still works for the core package; install the extras explicitly:

```sh
python -m pip install -e ".[dev,mcp]"
python -m pytest -q
```

The Python suite is deterministic and uses the built-in hash embedder; it does
not require Ollama or network access. The browser smoke is separate:

```sh
cd tests/ui
npm install
cd ../..
python tests/ui/run_smoke.py
```

Run the hardening gates before opening a pull request:

```sh
uv run --extra mcp --extra semantics --extra dev ruff check src tests
uv run --extra mcp --extra semantics --extra dev mypy src/atwintology
uv run --extra mcp --extra semantics --extra dev bandit -c pyproject.toml -r src/atwintology -q
uv lock --check
uv export --frozen --no-emit-project --extra mcp --extra semantics --extra dev \
  --format requirements-txt --output-file requirements-audit.txt
uv run --extra mcp --extra semantics --extra dev pip-audit --strict -r requirements-audit.txt
uv run --extra mcp --extra semantics --extra dev pytest tests/test_fuzz.py -q
uv run --extra mcp --extra semantics --extra dev pytest -q \
  --cov=atwintology --cov-report=term-missing --cov-fail-under=70
uv run --extra mcp --extra semantics --extra dev pytest tests/test_mcp.py \
  tests/test_mcp_stdio.py tests/test_mcp_parity.py -q
npm audit --audit-level=high --prefix tests/ui
npm audit --audit-level=high --prefix integrations/dsh-atwintology
```

`requirements-audit.txt` is generated and ignored; do not commit it. The
Atheris harnesses (`fuzz/`) and CodeQL run on Linux CI; the Atheris workflow
uses a separate hash-pinned Linux x86_64/CPython 3.12 requirements file, and
CodeQL analyzes Python and JavaScript/TypeScript. Run the full suite once before
opening a pull request; the `mcp` CI context enforces the 70% floor.

The smoke uses a system Chrome. Set `CHROME_PATH` if it is installed outside the
usual locations and Playwright cannot find it.

## Changing behavior

1. Write the behavior test first, or at least make the acceptance check
   falsifiable before editing.
2. Keep the public service/API contract stable unless the change is explicitly
   about it. `src/atwintology/lexicon.py` owns writes; `api.py` owns the HTTP
   boundary; `retrieval.py` owns read models.
3. Update the migration story if the schema changes. Schema version 1 is
   currently the only supported version; a new version needs a real upgrade
   path, not a silent reinterpretation.
4. If a threshold or limit changes, document what it changes and add a test
   that trips the new bound.
5. If a provider/model behavior changes, keep it optional and preserve the
   explicit degraded path.

## Style

- Use the standard library before adding a dependency. The runtime dependency is
  numpy and SQLite.
- `src/atwintology/` is shipped code. Tests live in `tests/`; benchmark code in
  `benchmarks/`; the browser smoke in `tests/ui/`.
- The browser client is plain HTML/CSS/JS with no build step. Do not introduce a
  bundler or a third-party script into the app.
- Use DOM text nodes for user text. Do not use `innerHTML` with data.
- UI language is plain, specific, and non-promotional. The interface already has
  a visual system; match it rather than adding a new one.
- The visual tokens are documented in [DESIGN.md](DESIGN.md). The product
  boundary is in [PRODUCT.md](PRODUCT.md).
- Keep the ruff, mypy, bandit, Hypothesis, MCP contract/parity, coverage, npm
  audit, Atheris, and CodeQL gates clean. Use the configured rules; do not add a
  broad ignore where a scoped fix or a documented invariant is possible.

## Security and privacy

- Do not commit a store, backup, credential, token, personal path, or a
  real-person transcript.
- A security change needs a test that shows the refusal path. If it affects
  permission, authentication, or data loss, request an independent review before
  merging.
- Keep model error text out of API responses and logs. Use the fixed labels in
  `errors.py`.
- The master token must never be requested from an agent or placed in a prompt.
- Do not put an MCP token in a command line. Use `ATWINTOLOGY_MCP_TOKEN`; the
  MCP is read-only and is not an OS sandbox ([docs/MCP.md](docs/MCP.md)).
- Dependency changes update `uv.lock`; releases are tag-driven and signed by
  GitHub's artifact attestation. See [docs/RELEASE.md](docs/RELEASE.md).

## Commits

Keep commits focused and readable. A feature commit, a test commit, and a docs
commit are better than one large commit. Do not amend someone else's published
history. Do not include generated caches, `.atwintology` data, or editor
settings.

## Reporting

For a bug, include the command, the error label, and the smallest input that
reproduces it. For a security issue, open a private GitHub security advisory on
the repository rather than a public issue.
