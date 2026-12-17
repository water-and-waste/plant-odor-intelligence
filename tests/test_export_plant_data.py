import pandas as pd

from analysis.export_plant_data import export


def test_export_removes_everything_that_can_name_a_person(tmp_path):
    source, output = tmp_path / "source", tmp_path / "output"
    source.mkdir()
    pd.DataFrame({
        "VarID": [1, 2, 3],
        "FullLocation": ["Plant\\Primary", "Plant\\Lab", "Plant\\Empty"],
        "ParameterName": ["PRIMARY TSS", "SAMPLE COLLECTED BY", "NO READINGS"],
        "Units": ["mg/L", None, "mg/L"],
        "VarType": ["P", "T", "P"],
        "Statistic": ["AVG", None, "AVG"],
        "ScadaTag": ["INVENTED.TAG", None, None],
    }).to_csv(source / "variables.csv", index=False)
    pd.DataFrame({
        "VarID": [1, 1, 1, 2],
        "DateTime": ["2026-01-02", "2026-01-01", "2026-01-03", "2026-01-01"],
        "Value": [5.5, 0.0, None, 1.0],
        "TextValue": ["5.5", "ND", "Zebulon", "Zebulon"],
    }).to_csv(source / "daily_long.csv.gz", index=False)

    assert export(source, output) == (2, 1)

    daily = pd.read_csv(output / "daily_long.csv.gz")
    assert list(daily.columns) == ["VarID", "DateTime", "Value"]
    assert daily.Value.tolist() == [0.0, 5.5]

    variables = (output / "variables.csv").read_text(encoding="utf8")
    assert "ScadaTag" not in variables and "INVENTED.TAG" not in variables
    assert "COLLECTED BY" not in variables and "NO READINGS" not in variables
