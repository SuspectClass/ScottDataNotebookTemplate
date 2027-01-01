# Synthetic voting participation

This worked example asks how participation varies across two elections and
across precincts in one election. Every record is invented. It demonstrates
a reproducible analytical report; it describes no actual voters or elections.

The denominator is the same frozen roster in both elections, with every member
assumed eligible in each. Participation records indicate whether someone
participated, never which candidate or party they supported.
Detailed calculations and table fields appear in the companion Data and Methods Guide.

**Summary.** 40 of the 60 roster members participated
in the 2025-11-04 election (**66.7%**). The sections below compare
participation across elections and across precincts.

## 1. How does participation compare across elections?

Each rate is distinct participants divided by all members of the frozen roster.
Dates are election calendar dates; no timestamp or timezone conversion is used.
Elections absent from the snapshot are rejected because coverage is unknown.

The frozen roster contains **60 invented voters**.
Participation was **75.0%** on 2024-11-05 and **66.7%**
on 2025-11-04, a signed change of **-8.3 percentage points**.
These are descriptive comparisons of an invented population, not explanations
of real election behavior.

![Participation by election among the same frozen synthetic voter roster; labels show participating voters over roster size.](media/election_participation.png)

**Table 1. Participation by election**

| Election date | Participants | Roster members | Participation (%) |
| --- | --- | --- | --- |
| 2024-11-05 | 45 | 60 | 75.0 |
| 2025-11-04 | 40 | 60 | 66.7 |

## 2. How does participation differ by precinct?

A left join retains roster members without a participation record. Blank
precincts form an explicit Unknown group; they are never dropped. Within each
group, the denominator is its roster members, including nonparticipants.

On 2025-11-04, **40/60** roster members
participated (**66.7%**). The roster includes **6**
people with an unknown precinct. Group counts reconcile to the full roster and
the election total. Small synthetic groups support no statistical inference.

![Participation in the selected election by synthetic precinct, including Unknown; labels show participating voters over roster size in each group.](media/precinct_participation.png)

**Table 2. Participation by precinct**

| Precinct | Roster members | Participants | Participation (%) |
| --- | --- | --- | --- |
| P01 | 18 | 12 | 66.7 |
| P02 | 18 | 12 | 66.7 |
| P03 | 18 | 12 | 66.7 |
| Unknown | 6 | 4 | 66.7 |

## Conclusion

This example retains all 60 roster members in its denominators,
accounts for 6 unknown precincts, and reconciles the selected
election's 40 participants across both summaries.
Reuse the mechanics with explicit source and eligibility definitions; do not
transfer these invented findings to a real population.

## Sources and methods

Source: the versioned synthetic `examples/data/voters.csv` and
`examples/data/participation.csv` snapshots, described in `examples/data/README.md`.
The run manifest records the exact input hashes and effective parameters.
Missing precincts are retained as Unknown. Unknown election coverage is an
error, not zero. The roster is fixed across elections; registration changes,
eligibility changes, causal effects, and vote choice are outside this example.
Reported rates are rounded to one decimal; calculations use unrounded values.
No random draws, network lookups, or implicit current-date parameters are used.
