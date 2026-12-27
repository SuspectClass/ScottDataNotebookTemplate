"""Export companion Data and Methods Guides for any report.

Guide identity is supplied by the caller; this module has no county-specific
content. The Word formatter is also used by reports that need table row and
figure accessibility formatting.
"""

from __future__ import annotations

import shutil
import subprocess
import tempfile
import xml.etree.ElementTree as ET
import zipfile
from collections.abc import Mapping
from pathlib import Path


def find_pandoc(purpose: str) -> str:
    """The Pandoc executable, or an error that finishes the sentence "Pandoc is required ..."."""
    pandoc = shutil.which("pandoc")
    if pandoc is None:
        raise RuntimeError(f"Pandoc is required {purpose}")
    return pandoc


def markdown_to_docx(pandoc: str, markdown: str, docx_path: Path, *,
                     title: str | None = None, resource_path: Path | None = None) -> None:
    """Convert Markdown text to a Word file; the caller then runs `finish_docx` on it.

    ``title`` becomes Word's Title style; ``resource_path`` is where images are found.
    Implicit figures are off, so descriptive alt text is not repeated as a visible caption.
    """
    command = [pandoc, "--from=markdown-implicit_figures", "--to=docx"]
    if title is not None:
        command.append(f"--metadata=title:{title}")
    if resource_path is not None:
        command.append(f"--resource-path={resource_path}")
    subprocess.run([*command, "--output", str(docx_path)], input=markdown, text=True, check=True)


def write_data_and_methods_guide(
    markdown: str, output_dir: str | Path, *,
    title: str,
    stem: str,
) -> tuple[Path, Path]:
    """Write the companion methods and schema documentation beside the report."""
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    markdown_path = output_dir / f"{stem}.md"
    docx_path = output_dir / f"{stem}.docx"
    pandoc = find_pandoc(f"to create {title}.")
    markdown_path.write_text(markdown.rstrip() + "\n", encoding="utf-8")
    # Use Word's Title style while retaining a conventional Markdown heading.
    markdown_to_docx(pandoc, markdown.removeprefix(f"# {title}\n"), docx_path, title=title)
    finish_docx(docx_path)
    return markdown_path, docx_path


def finish_docx(
    docx_path: Path, *, figure_descriptions: Mapping[str, str] | None = None,
) -> None:
    """Add figure descriptions and keep individual table rows on one page.

    Pandoc has already turned the Markdown into ``docx_path``; this edits that Word file
    afterwards, because Pandoc cannot do either of these:

    * every table row gets ``cantSplit``, so a row never breaks across a page;
    * a picture's alt text is set from ``figure_descriptions`` (image file name -> text).

    A ``.docx`` is a zip; both changes are made in ``word/document.xml``, which is why the
    XML namespaces below are needed to find the rows (``w:tr``) and pictures (``wp:inline``).
    """
    ns = {
        "w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main",
        "wp": "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing",
        "pic": "http://schemas.openxmlformats.org/drawingml/2006/picture",
    }
    ET.register_namespace("w", "http://schemas.openxmlformats.org/wordprocessingml/2006/main")
    ET.register_namespace("wp", ns["wp"])
    ET.register_namespace("a", "http://schemas.openxmlformats.org/drawingml/2006/main")
    ET.register_namespace("pic", ns["pic"])
    # beside the document, not under TMPDIR: it replaces the original in one step
    with tempfile.NamedTemporaryFile(dir=docx_path.parent, suffix=".docx", delete=False) as temp_file:
        temporary_docx = Path(temp_file.name)
    try:
        with zipfile.ZipFile(docx_path) as source, zipfile.ZipFile(temporary_docx, "w") as target:
            for item in source.infolist():
                data = source.read(item.filename)
                if item.filename == "word/document.xml":
                    root = ET.fromstring(data)
                    for row in root.findall(".//w:tr", ns):
                        properties = row.find("w:trPr", ns)
                        if properties is None:
                            properties = ET.Element(f"{{{ns['w']}}}trPr")
                            row.insert(0, properties)
                        if properties.find("w:cantSplit", ns) is None:
                            ET.SubElement(properties, f"{{{ns['w']}}}cantSplit")
                    for drawing in root.findall(".//wp:inline", ns):
                        picture = drawing.find(".//pic:cNvPr", ns)
                        description = drawing.find("wp:docPr", ns)
                        if picture is None or description is None:
                            continue
                        image_name = Path(picture.get("descr", "")).name
                        alt_text = (figure_descriptions or {}).get(image_name)
                        if alt_text:
                            picture.set("descr", image_name)
                            description.set("descr", alt_text)
                    data = ET.tostring(root, encoding="utf-8", xml_declaration=True)
                target.writestr(item, data)
        temporary_docx.replace(docx_path)
    finally:
        temporary_docx.unlink(missing_ok=True)


