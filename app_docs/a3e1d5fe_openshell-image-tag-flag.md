# `openshell_image.py --tag` prints only the image tag

## What changed and why

`scripts/openshell_image.py --print` wrote the image tag on its first line and then the whole Containerfile. Callers that wanted only the tag had to know that first-line convention, and the script never stated it. A project session passed the full `--print` output to `podman image exists`, got "invalid reference format", and had to work out the cause.

The script now has a `--tag` flag. It writes the tag and a newline, and nothing else. `--print`'s output is unchanged. The three callers that want only the tag now use `--tag`: the image check in `cookbooks/install.md` (step 7), the image check in `cookbooks/run_adw.md` (step 4), and the visualizer's `runScripts` in `factory.ts`. The script's docstring and `--help` now say what each flag writes.

## Behaviour

| Invocation | Stdout | Podman | Under `SSSF_ADW_ID` |
|---|---|---|---|
| no flag | builds the image, prints the tag on success | runs `podman build` | refuses, exit 1 |
| `--print` | tag line, then the Containerfile | none | works |
| `--tag` | tag line only | none | works |
| `--tag --print` | nothing; argparse usage error | none | exit 2 |

`--tag` shares the `--print` failure path. A bad `sandbox_python`, a host Python that can't be read, or a layout with no shared folder exits 2 with one `openshell_image: ...` line on stderr and nothing on stdout. A pinned Python below 3.11 is refused at import by `script_python.check`, before argparse runs, whichever flag is given.

## Files

- `.claude/skills/sssf/scripts/openshell_image.py`: `--print` and `--tag` share a mutually exclusive group. The `SSSF_ADW_ID` refusal is skipped for either flag. The docstring explains both forms.
- `.claude/skills/sssf/cookbooks/install.md` (step 7) and `.claude/skills/sssf/cookbooks/run_adw.md` (step 4): the image check is `podman image exists "$(... openshell_image.py --tag)"`. The "first line" wording is gone.
- `.claude/skills/sssf/apps/visualizer/server/factory.ts`: `runScripts` passes `--tag` and keeps `trim()`.
- `.claude/skills/sssf/references/config.md`: the refusal sentence now reads "unless `--print` or `--tag` is given".
- `docs/designs/openshell-sandbox.md`: "Who runs setup" names both flags.
- `docs/open.md`: the 2026-12-02 row for this item is removed.
- `specs/a3e1d5fe_openshell-image-tag-flag.md`: the plan this change followed.
- Tests: `.claude/skills/sssf/tests/test_openshell_image.py` (tag output, the first line of `--print` matching `--tag`, no Podman under `SSSF_ADW_ID`, failure parity, usage error, help text), `.claude/skills/sssf/tests/test_host_python.py` (the one-line failure case runs with `--print`, `--tag`, and no flag), `.claude/skills/sssf/tests/test_script_python.py` (`--tag` refuses the same way as `--print` for the pinned-Python cases), and `.claude/skills/sssf/apps/visualizer/server/factory.test.ts` (the image check passes `--tag`).

`--print` is not changed. Older write-ups that describe the first-line convention for `--print` are still accurate about `--print`. The new form for scripts is `--tag`. No `app_docs/` write-up is superseded.

## How to verify

From the repo root, for a repo with `sandbox: openshell`:

```
uv run --no-config --no-project .claude/skills/sssf/scripts/openshell_image.py --repo . --tag
uv run --no-config --no-project .claude/skills/sssf/scripts/openshell_image.py --repo . --print | head -1
```

Both should print the same `localhost/sssf-openshell:<12 hex>` line. `--tag --print` should exit 2 with a usage message.

Tests, from `.claude/skills/sssf`:

```
uv run --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest tests/test_openshell_image.py tests/test_host_python.py tests/test_script_python.py -m 'not pushes and not host_only'
```

And from `.claude/skills/sssf/apps/visualizer`: `bun test server/factory.test.ts`.

This document was written from the commit and the working tree. The test suites were not run in this documentation step.
