"""Small CLI behind Poe tasks; paths resolve relative to --project-root."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
from . import baseline
from .config import load_report
from .report_export import export_report
from .runner import execute, materialize


def hygiene(root: Path) -> None:
    paths = subprocess.check_output(["git", "ls-files", "-z"], cwd=root).decode().split("\0")
    forbidden = {"data", "exports", ".runs", ".notebook-baselines", ".venv"}
    bad = [p for p in paths if p and (Path(p).parts[0] in forbidden or p.endswith(".ipynb") or Path(p).name.startswith(".env"))]
    if bad:
        raise ValueError(f"Generated/private paths are tracked: {bad}")


def smoke(root: Path) -> Path:
    run = execute(root)
    import csv
    with (run / "report" / "tables" / "election_summary.tsv").open() as stream:
        rows = list(csv.DictReader(stream, delimiter="\t"))
    if [(row["Participants"], row["Roster members"]) for row in rows] != [("45", "60"), ("40", "60")]:
        raise AssertionError("Synthetic totals differ from independent fixture expectations")
    markdown = (run / "report" / "synthetic-voting.md").read_text()
    if "INTERNAL_DIAGNOSTIC" in markdown or "{roster_size" in markdown:
        raise AssertionError("Internal output or unresolved template leaked into report")
    guide = (run / "report" / "synthetic-voting-data-and-methods.md").read_text()
    if "## Input tables and validation" in markdown or "## Precinct calculations and Table 2" in markdown:
        raise AssertionError("Guide details leaked into main report")
    if "all 60 roster rows" not in guide or "numerators sum to 40" not in guide or "{roster_size" in guide:
        raise AssertionError("Guide calculations missing or unresolved")
    return run


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, default=Path.cwd(), help="Explicit project root; defaults to invocation directory")
    commands = parser.add_subparsers(dest="command", required=True)
    for command in ("execute", "materialize", "export", "smoke", "hygiene"):
        sub = commands.add_parser(command)
        if command in {"execute", "materialize", "export"}:
            sub.add_argument("--config", default="config/reports.toml")
            sub.add_argument("--report", default="synthetic-voting")
        if command == "execute":
            sub.add_argument("--input-root", type=Path)
            sub.add_argument("--output-root", type=Path)
            sub.add_argument("--parameters", default="{}", help="JSON object of declared non-secret report parameters")
            sub.add_argument("--timeout", type=int, default=120)
        if command == "materialize":
            sub.add_argument("--destination", type=Path, default=Path("notebooks/example_report.ipynb"))
        if command == "export":
            sub.add_argument("--notebook", type=Path, required=True)
            sub.add_argument("--destination", type=Path, required=True, help="New or empty directory")
    base = commands.add_parser("baseline").add_subparsers(dest="action", required=True)
    for action in ("capture", "repeat", "compare", "html", "accept", "self-test"):
        sub = base.add_parser(action)
        if action in {"capture", "accept"}:
            sub.add_argument("name")
        if action in {"capture", "repeat"}:
            sub.add_argument("--config", default="config/reports.toml")
            sub.add_argument("--report", default="synthetic-voting")
            sub.add_argument("--input-root", type=Path)
            sub.add_argument("--parameters", default="{}")
        if action in {"compare", "html"}:
            sub.add_argument("left", type=Path)
            sub.add_argument("right", type=Path)
            sub.add_argument("--destination", type=Path, required=True)
    args = parser.parse_args()
    root = args.project_root.resolve()
    try:
        if args.command == "hygiene":
            hygiene(root)
        elif args.command == "smoke":
            print(smoke(root))
        elif args.command == "materialize":
            report = load_report(root, args.config, args.report)
            materialize(root / report.source, root / args.destination)
            print(root / args.destination)
        elif args.command == "export":
            report = load_report(root, args.config, args.report)
            export_report(root / args.notebook, root / args.destination, report)
        elif args.command == "execute":
            print(execute(root, config=args.config, report_id=args.report, input_root=args.input_root,
                          output_root=args.output_root, parameters=json.loads(args.parameters), timeout=args.timeout))
        elif args.action == "self-test":
            baseline.self_test()
            print("Comparator self-test passed")
        elif args.action == "accept":
            baseline.accept(root, args.name)
            print(f"Accepted reviewed capture: {args.name}")
        elif args.action == "capture":
            print(baseline.capture(root, args.name, config=args.config, report_id=args.report,
                                   input_root=args.input_root, parameters=json.loads(args.parameters)))
        else:
            if args.action == "repeat":
                run, result = baseline.repeat(root, config=args.config, report_id=args.report,
                                              input_root=args.input_root, parameters=json.loads(args.parameters))
                print(run / "review" / "review.html")
            else:
                result = baseline.write_review(root / args.left, root / args.right, root / args.destination)
            print(json.dumps(result, indent=2))
            return 0 if result["outputs_equal"] else 1
    except (ValueError, OSError, RuntimeError, subprocess.CalledProcessError) as error:
        print(f"{type(error).__name__}: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
