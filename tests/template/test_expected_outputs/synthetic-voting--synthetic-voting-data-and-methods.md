# Synthetic Voting Data and Methods Guide

This companion to Synthetic voting participation documents the same saved run.
All records are invented; the fixed roster contains 60 members,
assumed eligible in both selected elections. Participation never records vote choice.

## Input tables and validation

Both CSV snapshots are read in place from the input directory; the run manifest records their hashes.
`voters.csv` has one row per voter; `participation.csv` has one row per voter/election.

| Input field | Meaning and preparation |
| --- | --- |
| voters.voter_id | Unique six-digit string identifier; leading zeros retained. |
| voters.precinct | Synthetic precinct; whitespace stripped, blanks become Unknown. |
| participation.voter_id | Six-digit string referencing exactly one roster member. |
| participation.election_date | ISO YYYY-MM-DD calendar date; no timezone conversion. |
| participation.method | absentee, in_person, or unknown; not used to select participants. |

Missing files/columns, empty roster, malformed IDs/dates, duplicate keys,
unmatched participants, and unrecognized methods fail validation. An election
absent from participation has unknown coverage and cannot be reported as zero.

## Election calculations and Table 1

Table `election_summary`: One row per configured election, in ELECTIONS order.
Artifact: `tables/election_summary.tsv`.

* **`Election date`**: Selected election, ISO calendar date. Derivation: Value from ELECTIONS; no timezone conversion.
* **`Participants`**: Unique voter/election participation records. Unit: voters. Derivation: Count of records for that election.
* **`Roster members`**: All members of the frozen roster, assumed eligible. Unit: voters. Derivation: Row count of voters.csv.
* **`Participation (%)`**: Share of the roster that participated. Unit: percent (0-100), one decimal. Derivation: 100 × Participants / Roster members from unrounded counts; displayed rounded.

The roster has 60 rows. Unrounded percentages drive chart heights and
the signed last-minus-first change of -8.3 percentage points.
Figure labels show counts.
Registration and eligibility changes are outside the fixed-roster model.

## Precinct calculations and Table 2

Table `precinct_summary`: One row per precinct in the focus election, sorted by label, including Unknown.
Artifact: `tables/precinct_summary.tsv`.

* **`Precinct`**: Normalized synthetic roster precinct. Derivation: Whitespace stripped; blank becomes Unknown.
* **`Roster members`**: All roster members in the precinct, including nonparticipants. Unit: voters. Derivation: Group size.
* **`Participants`**: Group members with a participation record in the focus election. Unit: voters. Derivation: Sum of 1/0 indicators from a one-to-one left join on voter_id.
* **`Participation (%)`**: Share of the precinct roster that participated. Unit: percent (0-100), one decimal. Derivation: 100 × Participants / Roster members from unrounded counts; displayed rounded.

For 2025-11-04, the full roster is left-joined to selected participation on
voter_id with one-to-one validation. Chart heights use unrounded rates.
Group denominators sum to 60; numerators sum to 40
and match the election summary. Unknown includes 6 members.
These small invented groups support no statistical or causal inference.

## Reproduction and precision

The companion report retains reader-facing definitions and limitations. This
guide provides the table/field details. TSVs use the report's display labels and
rounded rates, rather than full-precision calculation frames. Rates use percent
units (0–100); differences use percentage points. No random draws or current-date
defaults are used. The run manifest records the effective parameters, the Git state
the run started from, input and lockfile hashes, tool versions and the files written.
Inputs are read in place. See the project README for locked-environment execution
instructions.
Reproducibility does not establish the correctness of assumptions or interpretation.
