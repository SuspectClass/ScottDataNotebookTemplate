# Entirely synthetic voting snapshot, version 1

Created from arithmetic rules for this template, without consulting or copying
real voter records. No names, addresses, parties, birth dates, or vote choices.
IDs 000001–000060 are invented six-character strings. IDs 1–18 belong to P01,
19–36 to P02, 37–54 to P03; 55–60 have unknown precinct.

- `voters.csv`: one row per voter_id in a frozen roster, assumed eligible for both
  elections. Blank precinct means Unknown; it is retained in every denominator.
- `participation.csv`: one row per participating voter and election date; complete
  coverage of 2024-11-05 and 2025-11-04. IDs divisible by four do not participate
  in 2024; IDs divisible by three do not participate in 2025. Odd IDs use absentee,
  even IDs in_person. Method describes participation only, never vote choice.
- Expected totals: 60 roster members, 45/60 (75%) in 2024, 40/60 (66.666…%) in 2025.
  Focus election: P01, P02, P03 each 12/18; Unknown 4/6.

Dates are election calendar dates, with no time-of-day conversion. The same frozen
population makes arithmetic comparisons clear; real longitudinal analysis needs
historical eligibility/registration snapshots. This toy population supports no
inference about actual voters or election outcomes. Preserve these exact CSV bytes
with the source revision when reproducing a run. Zero-participation elections
would require an explicit coverage catalog; v1 rejects dates absent from the log
rather than interpreting missing coverage as zero.
