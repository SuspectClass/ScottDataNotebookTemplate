# ---
# jupyter:
#   jupytext:
#     cell_metadata_filter: tags
#     formats: ipynb,py:percent
#     notebook_metadata_filter: -kernelspec
#     text_representation:
#       extension: .py
#       format_name: percent
#       format_version: '1.3'
#       jupytext_version: 1.19.6
# ---

# %% [markdown]
# # Synthetic voting participation
#
# This worked example asks how participation varies across two elections and
# across precincts in one election. Every record is invented. It demonstrates
# a reproducible analytical report; it describes no actual voters or elections.
#
# The denominator is the same frozen roster in both elections, with every member
# assumed eligible in each. Participation records indicate whether someone
# participated, never which candidate or party they supported.
# Detailed calculations and table fields appear in the companion Data and Methods Guide.

# %% [markdown] tags=["markdown-template:summary", "deferred-markdown:summary"]
# **Summary.** {focus_participants:,} of the {roster_size:,} roster members participated
# in the {FOCUS_ELECTION} election (**{focus_rate:.1f}%**). The sections below compare
# participation across elections and across precincts.

# %% [markdown] tags=["report_internal"]
# ## Internal setup
# Save and sync interactive edits before switching representations. Automated runs
# inject absolute paths below; defaults support opening the notebook from the
# repository root or notebooks directory after materialization.

# %% tags=["parameters", "report_internal"]
PROJECT_ROOT = ".."
INPUT_ROOT = None
OUTPUT_ROOT = "exports/synthetic-voting"
TEMPLATE_NOTEBOOK_PATH = "notebooks/example_report.ipynb"
REPORT_CONFIG = "config/reports.toml"
REPORT_ID = "synthetic-voting"
AUTOMATED_RUN = False  # True when executed by `poe execute` or a snapshot, False in an interactive session
ELECTIONS = ["2024-11-05", "2025-11-04"]
FOCUS_ELECTION = "2025-11-04"
REPRODUCE_PUBLICATION = ""  # the published run the guide tells readers to reproduce; the runner sets it (see README)

# %% tags=["report_internal"]
from pathlib import Path
import matplotlib.pyplot as plt
from notebook_project.analysis import load_inputs, summarize_elections, summarize_precincts
from notebook_project.config import load_report, location_base
from civic_notebook_tools.authoring.figures import FigureManager, configure_style
from civic_notebook_tools.provenance.input_files import InputFiles
from notebook_project.interactive_report import InteractiveReport
from civic_notebook_tools.authoring.report_display import deferred_markdown, markdown, ReportDisplay, emit
from civic_notebook_tools.authoring.table_metadata import Column, Table
from civic_notebook_tools.authoring.report_templates import render_markdown_template, render_tagged_markdown_cells

project_root = Path(PROJECT_ROOT).resolve()
notebook_path = project_root / TEMPLATE_NOTEBOOK_PATH
report = load_report(project_root, REPORT_CONFIG, REPORT_ID)
input_location = INPUT_ROOT or report.input_root
input_root = location_base(project_root, input_location) / input_location
configure_style()
figman = FigureManager()
report_display = ReportDisplay()

# %% tags=["report_internal"]
# Record what each cell displays, so the last cell can write the report.
session = InteractiveReport(notebook_path)

# %% [markdown] tags=["report_internal"]
# ### Validate the snapshot
# Required schemas, six-character identifiers, unique keys, valid dates/methods,
# and referential integrity are checked before any calculation.

# %% tags=["report_internal"]
# Read every input through InputFiles: the run's manifest lists the files recorded here.
inputs = InputFiles(input_root, OUTPUT_ROOT if AUTOMATED_RUN else None)
voters, participation = load_inputs(inputs.file("voters.csv"), inputs.file("participation.csv"))
if FOCUS_ELECTION not in ELECTIONS:
    raise ValueError("Focus election must be in the selected elections")
roster_size = len(voters)
unknown_precinct = int(voters["precinct"].eq("Unknown").sum())
print("INTERNAL_DIAGNOSTIC: validation complete; excluded from reports")

# %% [markdown] tags=["data-guide:inputs", "report_internal"]
# ## Input tables and validation
#
# Both CSV snapshots are read in place from the input directory; the run manifest records their hashes.
# `voters.csv` has one row per voter; `participation.csv` has one row per voter/election.
#
# | Input field | Meaning and preparation |
# | --- | --- |
# | voters.voter_id | Unique six-digit string identifier; leading zeros retained. |
# | voters.precinct | Synthetic precinct; whitespace stripped, blanks become Unknown. |
# | participation.voter_id | Six-digit string referencing exactly one roster member. |
# | participation.election_date | ISO YYYY-MM-DD calendar date; no timezone conversion. |
# | participation.method | absentee, in_person, or unknown; not used to select participants. |
#
# Missing files/columns, empty roster, malformed IDs/dates, duplicate keys,
# unmatched participants, and unrecognized methods fail validation. An election
# absent from participation has unknown coverage and cannot be reported as zero.

# %% [markdown] tags=["data-guide:introduction", "report_internal"]
# # Synthetic Voting Data and Methods Guide
#
# This companion to Synthetic voting participation documents the same saved run.
# All records are invented; the fixed roster contains {roster_size:,} members,
# assumed eligible in both selected elections. Participation never records vote choice.

# %% [markdown] tags=["guide-slot:inputs", "report_internal"]
# (The guide shows "Input tables and validation" here; its text sits beside the validation code above.)

# %% [markdown]
# ## 1. How does participation compare across elections?
#
# Each rate is distinct participants divided by all members of the frozen roster.
# Dates are election calendar dates; no timestamp or timezone conversion is used.
# Elections absent from the snapshot are rejected because coverage is unknown.

# %%
election_summary = summarize_elections(voters, participation, ELECTIONS)
first_election = election_summary.iloc[0]
last_election = election_summary.iloc[-1]
rate_change_pp = float(last_election["participation_pct"] - first_election["participation_pct"])
first_rate = float(first_election["participation_pct"])
last_rate = float(last_election["participation_pct"])
first_date = str(first_election["election"])
last_date = str(last_election["election"])

# %% [markdown] tags=["markdown-template:overview", "report_internal"]
# The frozen roster contains **{roster_size:,} invented voters**.
# Participation was **{first_rate:.1f}%** on {first_date} and **{last_rate:.1f}%**
# on {last_date}, a signed change of **{rate_change_pp:+.1f} percentage points**.
# These are descriptive comparisons of an invented population, not explanations
# of real election behavior.

# %%
markdown(render_markdown_template("overview", globals(), notebook_path=notebook_path), "overview")

# %%
fig, ax = plt.subplots()
ax.bar(election_summary["election"], election_summary["participation_pct"], color="#286180", width=0.55)
ax.set(title="Participation across selected elections", ylabel="Share of frozen roster (%)", xlabel="Election date", ylim=(0, 105))
for i, row in election_summary.iterrows():
    ax.text(i, row["participation_pct"] + 2, f'{row["participants"]}/{row["roster"]}', ha="center")
figman.render(fig, "election_participation", alt_text=(
    "Participation by election among the same frozen synthetic voter roster; "
    "labels show participating voters over roster size."))

# %%
election_table = (
    Table("election_summary", "One row per configured election, in ELECTIONS order.", "tables/election_summary.tsv")
    .add_column(Column("Election date", "Selected election, ISO calendar date.", "Value from ELECTIONS; no timezone conversion."))
    .add_column(Column("Participants", "Unique voter/election participation records.", "Count of records for that election.", "voters"))
    .add_column(Column("Roster members", "All members of the frozen roster, assumed eligible.", "Row count of voters.csv.", "voters"))
    .add_column(Column("Participation (%)", "Share of the roster that participated.", "100 × Participants / Roster members from unrounded counts; displayed rounded.", "percent (0-100), one decimal"))
)
election_display = election_summary.rename(columns={"election": "Election date", "participants": "Participants", "roster": "Roster members", "participation_pct": "Participation (%)"}).copy()
election_display["Participation (%)"] = election_display["Participation (%)"].map(lambda value: f"{value:.1f}")
report_display.display_table(election_display, "Participation by election", "election_summary", election_table)
election_fields = election_table.guide_markdown()

# %% [markdown] tags=["data-guide:elections", "report_internal"]
# ## Election calculations and Table 1
#
# {election_fields}
#
# The roster has {roster_size:,} rows. Unrounded percentages drive chart heights and
# the signed last-minus-first change of {rate_change_pp:+.1f} percentage points.
# Figure labels show counts.
# Registration and eligibility changes are outside the fixed-roster model.

# %% [markdown]
# ## 2. How does participation differ by precinct?
#
# A left join retains roster members without a participation record. Blank
# precincts form an explicit Unknown group; they are never dropped. Within each
# group, the denominator is its roster members, including nonparticipants.

# %%
precinct_summary = summarize_precincts(voters, participation, FOCUS_ELECTION)
focus_participants = int(precinct_summary["participants"].sum())
assert int(precinct_summary["roster"].sum()) == roster_size
assert focus_participants == int(election_summary.loc[election_summary["election"].eq(FOCUS_ELECTION), "participants"].iloc[0])
focus_rate = focus_participants / roster_size * 100

# %% [markdown] tags=["markdown-template:precincts", "report_internal"]
# On {FOCUS_ELECTION}, **{focus_participants:,}/{roster_size:,}** roster members
# participated (**{focus_rate:.1f}%**). The roster includes **{unknown_precinct:,}**
# people with an unknown precinct. Group counts reconcile to the full roster and
# the election total. Small synthetic groups support no statistical inference.

# %%
markdown(render_markdown_template("precincts", globals(), notebook_path=notebook_path), "precincts")

# %%
fig, ax = plt.subplots()
ax.bar(precinct_summary["precinct"], precinct_summary["participation_pct"], color="#286180", width=0.6)
ax.set(title=f"Participation by precinct — {FOCUS_ELECTION}", ylabel="Share of precinct roster (%)", xlabel="Synthetic precinct", ylim=(0, 105))
for i, row in precinct_summary.iterrows():
    ax.text(i, row["participation_pct"] + 2, f'{row["participants"]}/{row["roster"]}', ha="center")
figman.render(fig, "precinct_participation", alt_text=(
    "Participation in the selected election by synthetic precinct, including Unknown; "
    "labels show participating voters over roster size in each group."))

# %%
precinct_table = (
    Table("precinct_summary", "One row per precinct in the focus election, sorted by label, including Unknown.", "tables/precinct_summary.tsv")
    .add_column(Column("Precinct", "Normalized synthetic roster precinct.", "Whitespace stripped; blank becomes Unknown."))
    .add_column(Column("Roster members", "All roster members in the precinct, including nonparticipants.", "Group size.", "voters"))
    .add_column(Column("Participants", "Group members with a participation record in the focus election.", "Sum of 1/0 indicators from a one-to-one left join on voter_id.", "voters"))
    .add_column(Column("Participation (%)", "Share of the precinct roster that participated.", "100 × Participants / Roster members from unrounded counts; displayed rounded.", "percent (0-100), one decimal"))
)
precinct_display = precinct_summary.rename(columns={"precinct": "Precinct", "participants": "Participants", "roster": "Roster members", "participation_pct": "Participation (%)"}).copy()
precinct_display["Participation (%)"] = precinct_display["Participation (%)"].map(lambda value: f"{value:.1f}")
report_display.display_table(precinct_display, "Participation by precinct", "precinct_summary", precinct_table)
precinct_fields = precinct_table.guide_markdown()

# %% [markdown] tags=["data-guide:precincts", "report_internal"]
# ## Precinct calculations and Table 2
#
# {precinct_fields}
#
# For {FOCUS_ELECTION}, the full roster is left-joined to selected participation on
# voter_id with one-to-one validation. Chart heights use unrounded rates.
# Group denominators sum to {roster_size:,}; numerators sum to {focus_participants:,}
# and match the election summary. Unknown includes {unknown_precinct:,} members.
# These small invented groups support no statistical or causal inference.

# %% [markdown]
# ## Conclusion

# %% [markdown] tags=["markdown-template:conclusion", "report_internal"]
# This example retains all {roster_size:,} roster members in its denominators,
# accounts for {unknown_precinct:,} unknown precincts, and reconciles the selected
# election's {focus_participants:,} participants across both summaries.
# Reuse the mechanics with explicit source and eligibility definitions; do not
# transfer these invented findings to a real population.

# %%
markdown(render_markdown_template("conclusion", globals(), notebook_path=notebook_path), "conclusion")

# %%
# The summary sits near the top of the report but needs numbers calculated above, so it
# is filled in here, once they exist (see the deferred-markdown tag on its cell).
deferred_markdown(render_markdown_template("summary", globals(), notebook_path=notebook_path), "summary")

# %% [markdown]
# ## Sources and methods
#
# Source: the versioned synthetic `examples/data/voters.csv` and
# `examples/data/participation.csv` snapshots, described in `examples/data/README.md`.
# The run manifest records the exact input hashes and effective parameters.
# Missing precincts are retained as Unknown. Unknown election coverage is an
# error, not zero. The roster is fixed across elections; registration changes,
# eligibility changes, causal effects, and vote choice are outside this example.
# Reported rates are rounded to one decimal; calculations use unrounded values.
# No random draws, network lookups, or implicit current-date parameters are used.

# %% [markdown] tags=["data-guide:reproduction", "report_internal"]
# ## Reproduction and precision
#
# The companion report retains reader-facing definitions and limitations. This
# guide provides the table/field details. TSVs use the report's display labels and
# rounded rates, rather than full-precision calculation frames. Rates use percent
# units (0–100); differences use percentage points. No random draws or current-date
# defaults are used. The run manifest records the effective parameters, the Git state
# the run started from, input and lockfile hashes, tool versions and the files written.
# Inputs are read in place. See the project README for locked-environment execution
# instructions.
# Reproducibility does not establish the correctness of assumptions or interpretation.
#
# {GUIDE_REPRODUCE_SECTION}

# %% tags=["report_internal"]
# The guide's "Reproducibility check". It is written only when the run was given the publication to point at
# (REPRODUCE_PUBLICATION: set the location in `[storage] guide_location`, see the README), and names the script
# by a tag, so the guide's text does not change from one commit to the next. The wording is a skeleton: a project
# makes it its own.
from notebook_project.storage.bootstrap import REPOSITORY, command as reproduce_command

GUIDE_REPRODUCE_REF = "reproduce-v1"  # the tag of this repository that holds the hosted script
GUIDE_REPRODUCE_SECTION = (
    "### Reproducibility check\n\n"
    "Anyone can rerun this report from the code and data it was made from and check that the new outputs "
    f"match the published ones. Once the [prerequisites](https://github.com/{REPOSITORY}#prerequisites) are "
    "installed, run this in a terminal:\n\n"
    f"```\n{reproduce_command(GUIDE_REPRODUCE_REF, REPRODUCE_PUBLICATION)}\n```\n\n"
    "It downloads the published report, the code that produced it and the input data, installs the code's "
    "locked environment, reruns the analysis and compares the results. It ends by saying whether the outputs "
    "are identical."
    if REPRODUCE_PUBLICATION else ""
)

# %%
# Render after all calculations; both documents are exported from the finished run.
for section_name, section_text in render_tagged_markdown_cells("data-guide", globals(), notebook_path=notebook_path):
    emit({"kind": "guide", "name": section_name, "text": section_text}, **{"text/markdown": section_text})

# %% tags=["report_internal"]
# Write the report from what has run. A run (poe execute, a snapshot) writes the files into its
# own output folder, and the runner then seals and publishes them. In an interactive session,
# build the report from what has run so far and preview it here: it refuses if a cell failed,
# has not run or was edited after it ran (pass allow_partial=True to preview work in progress),
# and its manifest says the export came from a session ("mixed"); `poe execute` gives a complete run.
if AUTOMATED_RUN:
    session.write(report, OUTPUT_ROOT)
else:
    session.export(report, project_root=project_root)
