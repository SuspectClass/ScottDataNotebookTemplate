"""Immutable captures and artifact comparison, adapted from local baseline runners."""
from datetime import datetime, timezone
import difflib
import html
import json
from pathlib import Path
import tempfile
from typing import cast
import xml.etree.ElementTree as ET
import zipfile
from .config import safe_name
from .runner import digest, execute, write_json


def manifest(run: Path) -> dict:
    data = json.loads((run / "manifest.json").read_text())
    if data.get("status") != "complete" or not data.get("artifacts"):
        raise ValueError(f"Not a complete run: {run}")
    return cast(dict, data)


def inventory(run: Path) -> dict[str, Path]:
    return {str(p.relative_to(run / "report")): p for p in sorted((run / "report").rglob("*")) if p.is_file()}


def canonical_docx(path: Path) -> dict[str, str]:
    """Compare document structure/style/media, excluding volatile core properties.

    ZIP packaging, compression and archive timestamps are not document behavior.
    docProps/core.xml contains generated creation/modification timestamps.
    """
    with zipfile.ZipFile(path) as archive:
        result = {}
        for name in sorted(archive.namelist()):
            if name == "docProps/core.xml":
                continue
            data = archive.read(name)
            result[name] = ET.canonicalize(data.decode("utf-8")) if name.endswith((".xml", ".rels")) else data.hex()
        return result


def compare(left: Path, right: Path) -> dict:
    a, b = manifest(left), manifest(right)
    af, bf = inventory(left), inventory(right)
    differences = []
    for name in sorted(set(af) | set(bf) | set(a["artifacts"]) | set(b["artifacts"])):
        if name not in af or name not in bf:
            differences.append({"artifact": name, "reason": "missing on one or both sides"})
        elif name not in a["artifacts"] or name not in b["artifacts"]:
            differences.append({"artifact": name, "reason": "artifact inventory changed"})
        elif name.endswith(".docx"):
            if canonical_docx(af[name]) != canonical_docx(bf[name]):
                differences.append({"artifact": name, "reason": "document structure/style/media changed"})
        elif af[name].read_bytes() != bf[name].read_bytes():
            differences.append({"artifact": name, "reason": "content changed"})
    provenance_keys = ("report_id", "parameters", "inputs", "source", "lock_sha256", "python", "packages", "pandoc")
    changed = [key for key in provenance_keys if a.get(key) != b.get(key)]
    return {"outputs_equal": not differences, "provenance_equal": not changed,
            "provenance_changed_fields": changed, "differences": differences}


def write_review(left: Path, right: Path, destination: Path) -> dict:
    result = compare(left, right)
    destination.mkdir(parents=True, exist_ok=True)
    write_json(destination / "comparison.json", result)
    blocks = ["<!doctype html><meta charset='utf-8'><title>Notebook baseline review</title>",
              "<style>body{font:16px system-ui;margin:2rem;max-width:1100px}pre{white-space:pre-wrap}img{max-width:100%}section{border-top:1px solid #aaa;margin-top:2rem}</style>",
              "<h1>Notebook baseline review</h1>", "<pre>" + html.escape(json.dumps(result, indent=2)) + "</pre>"]
    af, bf = inventory(left), inventory(right)
    for diff in result["differences"]:
        name = diff["artifact"]
        blocks.append("<section><h2>" + html.escape(name) + "</h2>")
        if name in af and name in bf and name.endswith((".md", ".tsv", ".csv", ".json")):
            delta = difflib.unified_diff(af[name].read_text().splitlines(), bf[name].read_text().splitlines(), fromfile="accepted/" + name, tofile="candidate/" + name)
            blocks.append("<pre>" + html.escape("\n".join(delta)) + "</pre>")
        elif name.endswith(".png"):
            import base64
            for label, files in (("Accepted", af), ("Candidate", bf)):
                if name in files:
                    encoded = base64.b64encode(files[name].read_bytes()).decode("ascii")
                    blocks.append(f"<h3>{label}</h3><img alt='{label} figure' src='data:image/png;base64,{encoded}'>")
        blocks.append("</section>")
    (destination / "review.html").write_text("\n".join(blocks), encoding="utf-8")
    return result


def capture(root: Path, name: str, **kwargs) -> Path:
    safe_name(name)
    destination = root / ".notebook-baselines" / "captures" / name
    if destination.exists():
        raise FileExistsError(f"Capture already exists: {name}")
    run = execute(root, output_root=root / ".notebook-baselines" / "candidates", **kwargs)
    destination.parent.mkdir(parents=True, exist_ok=True)
    # Directory rename fails if a concurrent operation has already created it.
    if destination.exists():
        raise FileExistsError(f"Capture already exists: {name}")
    run.rename(destination)
    return destination


def accept(root: Path, name: str) -> None:
    safe_name(name)
    base = root / ".notebook-baselines"
    run = base / "captures" / name
    data = manifest(run)
    files = inventory(run)
    if set(files) != set(data["artifacts"]) or any(digest(files[n]) != h for n, h in data["artifacts"].items()):
        raise ValueError("Capture artifacts were modified or are incomplete")
    record = {"capture": name, "manifest_sha256": digest(run / "manifest.json"),
              "accepted_at": datetime.now(timezone.utc).isoformat()}
    temporary = base / ".current.tmp"
    write_json(temporary, record)
    temporary.replace(base / ".current")
    with (base / "acceptance.jsonl").open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(record) + "\n")


def accepted(root: Path) -> Path:
    base = root / ".notebook-baselines"
    if not (base / ".current").is_file():
        raise FileNotFoundError("No accepted baseline. Capture, review, then explicitly accept a capture ID.")
    record = json.loads((base / ".current").read_text())
    run = base / "captures" / safe_name(record["capture"])
    if digest(run / "manifest.json") != record["manifest_sha256"]:
        raise ValueError("Accepted capture manifest has changed")
    data = manifest(run)
    files = inventory(run)
    if set(files) != set(data["artifacts"]) or any(digest(files[n]) != h for n, h in data["artifacts"].items()):
        raise ValueError("Accepted capture artifacts have changed")
    return run


def repeat(root: Path, **kwargs) -> tuple[Path, dict]:
    left = accepted(root)  # Fail before execution when the baseline is absent.
    right = execute(root, output_root=root / ".notebook-baselines" / "candidates", **kwargs)
    return right, write_review(left, right, right / "review")


def self_test() -> None:
    with tempfile.TemporaryDirectory(prefix="notebook-comparator-") as directory:
        root = Path(directory)
        for name in ("accepted", "candidate"):
            report = root / name / "report"
            report.mkdir(parents=True)
            (report / "report.md").write_text("Participants: 40\n")
            write_json(root / name / "manifest.json", {"status": "complete", "artifacts": {"report.md": digest(report / "report.md")}})
        assert compare(root / "accepted", root / "candidate")["outputs_equal"]
        (root / "candidate" / "report" / "report.md").write_text("Participants: 41\n")
        if compare(root / "accepted", root / "candidate")["outputs_equal"]:
            raise AssertionError("Comparator did not detect a deliberate substantive change")
