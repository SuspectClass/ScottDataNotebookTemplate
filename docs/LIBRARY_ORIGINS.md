# Local shared-library adaptations

These helpers are local copies/adaptations, with no runtime dependency on sibling
repositories. Source inspection date: 2026-11-08. Keep fixes portable and consult
this inventory before copying another version back into a project.

| Template helper | Existing source | Retained and changed behavior |
| --- | --- | --- |
| `figures.FigureManager` | DeportationData `deportation/report_figures.py`, itself adapted from FlockData `flock/plots.py` | Retains per-run numbering, title discovery/prefix replacement, semantic names, PNG rendering, and closing figures. Adds duplicate-name validation, mandatory alt text, portable saved-output identity; exporter owns final file placement. Journey Sankey logic stays in its domain project. |
| `report_display.ReportDisplay` | FlockData `flock/report_display.py` | Retains per-run numbered captions and bounded interactive previews. Report tables use explicit semantic identity and portable Markdown/TSV rather than relying on Styler HTML. Previews remain notebook-only. |
| `report_templates` | DeportationData `deportation/report_templates.py` | Adapts exact-path tagged Markdown lookup and Python format-map rendering. Adds simple-placeholder restrictions and whole-notebook duplicate checks. |
| `report_export` | DeportationData `deportation/report_export.py`, `macomb_report_export.py`; FlockData `flock/report_export.py` | Adapts tag filtering, saved output selection, Markdown intermediate/media and Pandoc conversion. Removes report filenames and deferred-template MIME assumptions. Uses the versioned generic display contract. |
| `baseline` / `runner` | DeportationData and FlockData `baseline_runner.py` / `baseline_adapter.py` | Carries over isolated execution, input/source fingerprints, required-artifact comparison, separate capture/repeat/review and comparator self-test. Replaces project mirror/symlink adapters with explicit configuration and preserved input bytes. The large legacy runner is not copied wholesale. |

No voter, API, authentication, geography, redaction, or journey-selection code or
real data has been copied from NoviDems or the other reference projects. The CSV
fixtures were generated independently from the rules in examples/data/README.md.
