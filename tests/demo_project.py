"""A small throwaway project that the publishing, comparing and reproducing tests share."""

CONFIG = """
[[reports]]
id = "demo"
source = "notebooks/demo.py"
slug = "demo"
title = "Demo"
input_root = "../data"
required_templates = []
required_tables = []
required_artifacts = ["demo.md", "demo.docx"]
"""
LABEL = "demo/default"  # what the snapshot code calls a report's one run
