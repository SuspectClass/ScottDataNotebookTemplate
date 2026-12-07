import pandas as pd
import pytest
from notebook_project.analysis import load_inputs, summarize_elections, summarize_precincts


def test_frozen_population_and_unknown_precincts(inputs):
    voters, participation = load_inputs(inputs / "voters.csv", inputs / "participation.csv")
    assert voters.iloc[0]["voter_id"] == "000001"
    assert voters["precinct"].eq("Unknown").sum() == 6
    summary = summarize_elections(voters, participation, ["2024-11-05", "2025-11-04"])
    assert summary["participants"].tolist() == [45, 40]
    assert summary["roster"].tolist() == [60, 60]
    assert summary["participation_pct"].tolist() == pytest.approx([75, 200 / 3])
    groups = summarize_precincts(voters, participation, "2025-11-04")
    assert groups["participants"].tolist() == [12, 12, 12, 4]
    assert groups["roster"].tolist() == [18, 18, 18, 6]


@pytest.mark.parametrize("fault", ["duplicate_roster", "duplicate_participation", "unmatched", "bad_date", "bad_method", "missing_column", "empty_roster", "bad_id"])
def test_input_contract_failures(inputs, fault):
    voters = pd.read_csv(inputs / "voters.csv", dtype=str, keep_default_na=False)
    records = pd.read_csv(inputs / "participation.csv", dtype=str)
    if fault == "duplicate_roster":
        voters = pd.concat([voters, voters.iloc[:1]])
    elif fault == "duplicate_participation":
        records = pd.concat([records, records.iloc[:1]])
    elif fault == "unmatched":
        records.loc[0, "voter_id"] = "999999"
    elif fault == "bad_date":
        records.loc[0, "election_date"] = "not-a-date"
    elif fault == "bad_method":
        records.loc[0, "method"] = "guessed"
    elif fault == "missing_column":
        voters = voters.drop(columns="precinct")
    elif fault == "empty_roster":
        voters = voters.iloc[:0]
    elif fault == "bad_id":
        voters.loc[0, "voter_id"] = "1"
    voters.to_csv(inputs / "voters.csv", index=False)
    records.to_csv(inputs / "participation.csv", index=False)
    with pytest.raises(ValueError):
        load_inputs(inputs / "voters.csv", inputs / "participation.csv")


def test_unknown_election_and_nonparticipants(inputs):
    voters, participation = load_inputs(inputs / "voters.csv", inputs / "participation.csv")
    with pytest.raises(ValueError, match="not covered"):
        summarize_elections(voters, participation, ["2030-11-05"])
    empty = participation.iloc[:0]
    groups = summarize_precincts(voters, empty, "2025-11-04")
    assert groups["participants"].sum() == 0
    assert groups["roster"].sum() == 60
