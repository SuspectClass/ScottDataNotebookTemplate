"""Synthetic voting example. No election eligibility or vote choice is inferred."""
from pathlib import Path
import pandas as pd


def load_inputs(voters_csv: Path, participation_csv: Path) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Return roster (one row/voter_id) and participation (one row/voter/date).

    IDs are strings. Blank precinct is retained as Unknown. All roster members
    are assumed eligible for every configured election in this synthetic study.
    An empty participation file can be loaded for validation, but election
    summaries reject absent coverage; absent files are errors, never zero.
    """
    voters = pd.read_csv(voters_csv, dtype="string", keep_default_na=False)
    participation = pd.read_csv(participation_csv, dtype="string", keep_default_na=False)
    for frame, columns in ((voters, {"voter_id", "precinct"}),
                           (participation, {"voter_id", "election_date", "method"})):
        if not columns.issubset(frame.columns):
            raise ValueError(f"Missing required columns: {sorted(columns - set(frame.columns))}")
        if frame["voter_id"].str.fullmatch(r"[0-9]{6}").eq(False).any():
            raise ValueError("voter_id must be a six-digit string")
    if voters.empty or voters["voter_id"].duplicated().any():
        raise ValueError("Roster must be nonempty with unique voter IDs")
    if participation.duplicated(["voter_id", "election_date"]).any():
        raise ValueError("Duplicate voter/election participation")
    if not participation["voter_id"].isin(voters["voter_id"]).all():
        raise ValueError("Participation contains an unmatched voter ID")
    dates = pd.to_datetime(participation["election_date"], format="%Y-%m-%d", errors="raise")
    if not dates.dt.strftime("%Y-%m-%d").eq(participation["election_date"]).all():
        raise ValueError("Election dates must use ISO YYYY-MM-DD")
    if not participation["method"].isin(["absentee", "in_person", "unknown"]).all():
        raise ValueError("Unknown participation method")
    voters["precinct"] = voters["precinct"].str.strip().replace("", "Unknown")
    return voters, participation


def summarize_elections(voters: pd.DataFrame, participation: pd.DataFrame, elections: list[str]) -> pd.DataFrame:
    """One row/election: participants, roster denominator, percentage (0–100)."""
    if not elections or len(set(elections)) != len(elections):
        raise ValueError("Select at least one unique election")
    for election in elections:
        if pd.Timestamp(election).strftime("%Y-%m-%d") != election:
            raise ValueError("Select ISO election dates")
    if not set(elections).issubset(set(participation["election_date"])):
        raise ValueError("Selected election is not covered by this snapshot")
    counts = participation.groupby("election_date").size().reindex(elections, fill_value=0)
    return pd.DataFrame({"election": elections, "participants": counts.to_numpy(),
                         "roster": len(voters), "participation_pct": counts.to_numpy() / len(voters) * 100})


def summarize_precincts(voters: pd.DataFrame, participation: pd.DataFrame, election: str) -> pd.DataFrame:
    """One row/precinct, using a left join to retain every nonparticipant."""
    selected = participation.loc[participation["election_date"].eq(election), ["voter_id"]].copy()
    selected["participated"] = 1
    joined = voters.merge(selected, on="voter_id", how="left", validate="one_to_one")
    joined["participated"] = joined["participated"].fillna(0).astype(int)
    grouped = joined.groupby("precinct", sort=True).agg(roster=("voter_id", "size"), participants=("participated", "sum")).reset_index()
    grouped["participation_pct"] = grouped["participants"] / grouped["roster"] * 100
    return grouped
