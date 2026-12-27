"""A small throwaway project that the publishing, comparing and reproducing tests share."""

CONFIG = """
[reports.demo]
source = "notebooks/demo.py"
slug = "demo"
title = "Demo"
input_root = "../data"
required_templates = []
"""
LABEL = "demo/default"  # what the snapshot code calls a report's one run
