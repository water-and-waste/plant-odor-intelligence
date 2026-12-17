"""
Copies plant WIMS daily readings into data/plant/ without anything that can name a person.

Run from the repo root: .venv\\Scripts\\python -m analysis.export_plant_data "<WIMS pull folder>"

TextValue can hold names, such as who collected a sample, so it is never copied. Text-type
variables are dropped because their Value is only a placeholder. SCADA tags aren't needed by
the analysis, so they stay out too. Value keeps WIMS's coding: ND is stored as 0 or a reporting
limit, and Light/Medium/Heavy as 1/2/3.
"""
from __future__ import annotations

import gzip
import sys
from pathlib import Path

import pandas as pd

OUTPUT = Path("data/plant")
TEXT_VARIABLE = "T"
VARIABLE_COLUMNS = ["VarID", "FullLocation", "ParameterName", "Units", "VarType", "Statistic"]


def export(source: Path, output: Path = OUTPUT) -> tuple[int, int]:
    """Writes the two files and returns how many readings and variables were kept."""
    variables = pd.read_csv(source / "variables.csv")
    daily = pd.read_csv(source / "daily_long.csv.gz", usecols=["VarID", "DateTime", "Value"], low_memory=False)

    numeric = variables.loc[variables.VarType != TEXT_VARIABLE, "VarID"]
    daily = daily[daily.VarID.isin(numeric)].dropna(subset=["Value"]).sort_values(["VarID", "DateTime"])
    variables = variables[variables.VarID.isin(daily.VarID)][VARIABLE_COLUMNS]

    output.mkdir(parents=True, exist_ok=True)
    variables.to_csv(output / "variables.csv", index=False, lineterminator="\n")
    # A fixed timestamp means an unchanged pull produces an identical file, so git stores nothing new.
    with open(output / "daily_long.csv.gz", "wb") as raw, gzip.GzipFile(fileobj=raw, mode="wb", filename="", mtime=0) as gz:
        gz.write(daily.to_csv(index=False, lineterminator="\n").encode("utf8"))
    return len(daily), len(variables)


if __name__ == "__main__":
    readings, kept = export(Path(sys.argv[1]))
    print(f"{readings} readings across {kept} variables written to {OUTPUT}")
