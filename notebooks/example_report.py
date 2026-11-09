# ---
# jupyter:
#   jupytext:
#     formats: ipynb,py:percent
#     text_representation:
#       extension: .py
#       format_name: percent
#       format_version: '1.3'
#   kernelspec:
#     display_name: Python 3 (project environment)
#     language: python
#     name: python3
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

# %% [markdown] tags=["report_internal"]
# ## Internal setup
# Save and sync interactive edits before switching representations. Automated runs
# inject absolute paths below; defaults support opening the notebook from the
# repository root or notebooks directory after materialization.

# %% tags=["parameters", "report_internal"]
PROJECT_ROOT = ".."
INPUT_ROOT = "examples/data"
OUTPUT_ROOT = "exports/interactive"
TEMPLATE_NOTEBOOK_PATH = "notebooks/example_report.ipynb"
REPORT_CONFIG = "config/reports.toml"
REPORT_ID = "synthetic-voting"
ELECTIONS = ["2024-11-05", "2025-11-04"]
FOCUS_ELECTION = "2025-11-04"

# %% tags=["report_internal"]
from pathlib import Path
import matplotlib.pyplot as plt
from notebook_project.analysis import load_inputs, summarize_elections, summarize_precincts
from notebook_project.config import load_report
from notebook_project.figures import FigureManager, configure_style
from notebook_project.report_display import markdown, ReportDisplay
from notebook_project.report_templates import render_markdown_template

project_root = Path(PROJECT_ROOT).resolve()
input_root = project_root / INPUT_ROOT
notebook_path = project_root / TEMPLATE_NOTEBOOK_PATH
report = load_report(project_root, REPORT_CONFIG, REPORT_ID)
configure_style()
figman = FigureManager(report.figures)
report_display = ReportDisplay()

# %% [markdown] tags=["report_internal"]
# ### Validate the snapshot
# Required schemas, six-character identifiers, unique keys, valid dates/methods,
# and referential integrity are checked before any calculation.

# %% tags=["report_internal"]
voters, participation = load_inputs(input_root)
if FOCUS_ELECTION not in ELECTIONS:
    raise ValueError("Focus election must be in the selected elections")
roster_size = len(voters)
unknown_precinct = int(voters["precinct"].eq("Unknown").sum())
print("INTERNAL_DIAGNOSTIC: validation complete; excluded from reports")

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
figman.render(fig, "election_participation")

# %%
election_display = election_summary.rename(columns={"election": "Election date", "participants": "Participants", "roster": "Roster members", "participation_pct": "Participation (%)"}).copy()
election_display["Participation (%)"] = election_display["Participation (%)"].map(lambda value: f"{value:.1f}")
report_display.display_table(election_display, "Participation by election", "election_summary")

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
figman.render(fig, "precinct_participation")

# %%
precinct_display = precinct_summary.rename(columns={"precinct": "Precinct", "participants": "Participants", "roster": "Roster members", "participation_pct": "Participation (%)"}).copy()
precinct_display["Participation (%)"] = precinct_display["Participation (%)"].map(lambda value: f"{value:.1f}")
report_display.display_table(precinct_display, "Participation by precinct", "precinct_summary")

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
