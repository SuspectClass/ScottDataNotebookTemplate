DEFERRED_MARKDOWN_MIME = "application/vnd.flock.deferred-markdown+json"


def preview_deferred_markdown(key, text):
    """Display a final preview and persist its text for saved-notebook export."""
    from IPython.display import display

    data = {DEFERRED_MARKDOWN_MIME: {key: text}, "text/plain": ""}
    if text:
        data["text/markdown"] = text
    display(data, raw=True)


def resolve_deferred_markdown(notebook, values=None):
    """Resolve the executive-summary template in its original Markdown cell.

    Final previews persist only the resolved text, so CLI export does not need
    analytical globals. Interactive export can supply the current text directly.
    An empty string deliberately omits a block (for example, commentary off).
    Missing or duplicate slots/values fail rather than using an old preview.
    """
    resolved = {}
    if values is None:
        for cell in notebook.cells:
            for output in cell.get("outputs", []):
                for key, text in output.get("data", {}).get(DEFERRED_MARKDOWN_MIME, {}).items():
                    if key in resolved:
                        raise ValueError(f"Duplicate deferred Markdown value: {key}")
                    resolved[key] = text
    else:
        resolved.update(values)
    resolved.pop('data-methods-guide', None)
    seen = set()
    excluded = set()
    for cell in notebook.cells:
        tags = cell.metadata.get("tags", [])
        keys = [tag.split(":", 1)[1] for tag in tags
                if tag == "markdown-template:executive-summary"]
        if "report_internal" in tags:
            excluded.update(keys)
            continue
        if not keys:
            continue
        if cell.cell_type != "markdown" or len(keys) != 1 or keys[0] in seen:
            raise ValueError("The executive-summary template must be a unique Markdown cell")
        key = keys[0]
        seen.add(key)
        if key not in resolved or not isinstance(resolved[key], str):
            raise ValueError(f"Missing final Markdown for {key}; run notebook finalization first")
        cell.source = resolved[key]
        cell.metadata["tags"] = [tag for tag in tags if tag != f"markdown-template:{key}"]
    if set(resolved) - seen - excluded:
        raise ValueError(f"Deferred Markdown has no source slot: {sorted(set(resolved) - seen - excluded)}")
    return notebook
