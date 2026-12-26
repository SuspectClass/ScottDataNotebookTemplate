# Agent instructions for the template repository

This repository is a template for reproducible data notebook projects and contains a working synthetic example. **Also follow `AGENTS.project.md`**: its rules apply to the example and to every project cloned from this template (setup moves it to a clone's `AGENTS.md`). The rules below apply only to maintaining the template.

This repository demonstrates a reproducible analysis with entirely invented voting
participation data. The example compares participation across two elections and
synthetic precincts; it does not contain real voter data or vote choices. Its core
contracts are the roster and participation schemas in `examples/data/README.md`,
report IDs/parameters/artifacts in `config/reports.toml`, and the template design
and contracts in `docs/DESIGN.md`.

## Template maintenance

- Read `docs/DESIGN.md` before changing the scaffold. It defines the design decisions, contracts, and release acceptance test.
- Keep this example's data wholly synthetic. Its fixed roster assumes eligibility in both configured elections; participation means participation only. Retain leading-zero string IDs and the explicit Unknown precinct. An absent election is unknown coverage, not zero participation.
- Keep the template small: no unrelated additions. A generator, separately released framework, remote storage integration, or migration of existing projects requires a concrete task. Small is not a reason to omit features of imported tools.
- Take tools from other projects by **copying, then generalizing**; never reimplement one from a description or plan (details: `docs/IMPORTING.md`). Source projects are read-only, and private inputs, names, absolute paths and domain assumptions must not survive generalization, but command syntax and features do.
  - First commit: a verbatim copy of the source, with its repository, commit and file paths in the commit message (reword an unpushed copy commit that lacks them). If the source is unavailable, stop and ask.
  - Next: generalize (move project-specific names, paths and hardcoded values into config or an adapter), and port plus add tests, as separate commits.
  - Preserve the interface (commands, flags, outputs, config keys) and behavior under default config. Ask before changing either.
  - Every source feature must end up kept, generalized, or omitted with owner approval. Report gaps; never describe a partial port as the same tool. Small is not a reason to omit features of imported tools.
  - Projects specialize what they copy from the template; welcome their improvements back as small, general, tested changes.
- After factoring code out into the CivicNotebookTools library, or moving its pin, check that the generated report did not change unexpectedly. `poe check` compares the example reports' Markdown and tables with the copies in `tests/template/test_expected_outputs/`; when a change to them is intended, rewrite them with `poetry run pytest tests/template --regen-all` and review that diff before committing it. It compares no figures or Word files, so for library work also capture before the change (`poe snapshot capture --no-cleanup`, or use a baseline from before it), capture again after, and run `poe snapshot compare <before> latest`. Explain every difference, do not `accept` one just to make the comparison pass, and give the result in the pull request.
- Put tests that only make sense in the template (such as those of `scripts/setup_project.py`) in `tests/template/`: setup deletes that directory from a clone, so a project's first `poe check` does not run them.
- Update `docs/FEATURES.md` in the same commit as any change that moves a feature's files, changes module imports, or adds, removes or changes the interface of a feature.
- Keep `AGENTS.project.md` and `README.project.md` free of template-maintainer rules and template history: they become a clone's `AGENTS.md` and `README.md`. Rules about the template belong here and in `README.md`.
- For a new template release, rerun twice from preserved synthetic inputs in independent directories without network access, test comparator change detection, and verify a renamed copy works.
- For a new template release, also check the hosted reproduce script: `git diff $(git tag --list 'reproduce-v*' --sort=-v:refname | head -1) -- scripts/bootstrap.sh scripts/bootstrap.py`. If it changed, cut the next tag (`reproduce-v2`) and update `GUIDE_REPRODUCE_REF` in `notebooks/example_report.py`. Never move a tag a published guide uses.
