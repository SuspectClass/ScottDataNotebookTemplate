# Importing tools from other projects

This repository collects tools that proved useful in other notebook projects, so
later projects can copy them from one consistent place. Importing means **copy,
then generalize**. Do not reimplement a tool from a description, plan, or memory
of how it worked.

## Process

Do each step as a separate commit so every change stays reviewable against the
original.

1. **Copy verbatim.** Copy the source files unchanged into the package. Put
   the source repository and commit in the commit message; git history is the
   provenance record. If the source is missing, private, or unreadable, stop
   and ask; do not reconstruct it.
2. **Inventory.** List the source's features: commands, subcommands, flags,
   config keys, output files and formats, report/comparison types, and tests.
   Keep the working inventory in `plans/`. Every item must end up marked as one
   of:
   - kept unchanged;
   - generalized (say how);
   - omitted, with the owner's approval and the reason.

   Nothing may be silently missing. Report generalized and omitted items in the
   PR description, then discard the inventory.
3. **Generalize.** Remove project-specific content from the copy: hardcoded
   names, paths, report IDs, column names, domain assumptions, and private data.
   Move what varies into `config/` or an adapter module (for example,
   `snapshot_adapter.py`), keeping the copied core recognizable. Change only
   what generalization requires.
4. **Test.** Port the source's tests first and make them pass. Then add tests
   for the new seams (config loading, adapter behavior, failure contracts) and
   for gaps in the original coverage.
5. **Check parity.** Where possible, run the original and the imported tool on
   the same input and compare their outputs. Report the result, including any
   intended differences, in the PR description. Do not commit it.
6. **Document.** Describe the tool where its reader will look (see the
   documentation placement rules in `AGENTS.md`, or `AGENTS.project.md` in the template): usage in `--help`, a short
   README summary, and a comment on each non-obvious change to copied code. Do
   not commit a history of the import, a diff against the source, or source
   hashes.

## Rules

- **Generalization must not change behavior.** Under default or example
  configuration, the tool behaves as the source did. Generalization changes
  where values come from, not what the tool does.
- **Preserve the interface.** Keep CLI names, subcommands, flags, output
  formats, file layouts, and config keys. Do not rename or reshape them for
  style or consistency. If an interface change seems warranted, propose it and
  wait for approval.
- **Do not drop features to keep things small.** A feature that cannot be
  generalized yet stays in, behind configuration, or is reported as a gap.
- **Do not claim a partial import is complete.** State what is missing or
  changed. Never describe a simpler substitute as the same tool.
- **No runtime dependency on the source project.** Vendored copies are expected.
- **Improvements come after parity.** Bug fixes and new features belong in later
  commits, described as such, after the generalized copy is at parity.
