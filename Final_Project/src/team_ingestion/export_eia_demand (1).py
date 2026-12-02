"""
Export hourly electricity demand from the EIA API using the project's eia_client.

Output columns: Region, Timestamp, Electricity_Demand_MW, Source

Usage (from the project root, with EIA_API_KEY set in .env or the environment):
    python export_eia_demand.py --regions NYIS CISO ERCO --start 2025-01-01T00 --end 2025-12-31T23 --format csv
    python export_eia_demand.py --regions NYIS --format json
"""
import argparse
import sys
from pathlib import Path

import pandas as pd

# Make `src` importable when the script sits in the project root
sys.path.insert(0, str(Path(__file__).resolve().parent))

from src.ingest.eia_client import fetch_eia_data  # noqa: E402

COLUMNS = ["Region", "Timestamp", "Electricity_Demand_MW", "Source"]


def build_dataset(regions: list[str], start: str, end: str) -> pd.DataFrame:
    frames = []
    for region in regions:
        # type "D" = Demand in the EIA region-data endpoint
        df, _payload, meta = fetch_eia_data(
            respondent=region, data_type="D", start=start, end=end, length=5000
        )
        print(f"[{region}] rows fetched: {meta['total_rows']}")
        if df.empty:
            print(f"[{region}] WARNING: no data returned", file=sys.stderr)
            continue
        out = pd.DataFrame(
            {
                "Region": df["respondent"],
                # eia_client already parses `period` as UTC datetimes
                "Timestamp": df["period"].dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
                # EIA reports hourly demand in megawatthours; for a 1-hour
                # interval, MWh == average MW over that hour.
                "Electricity_Demand_MW": df["value"],
                "Source": "EIA",
            }
        )
        frames.append(out)

    if not frames:
        raise RuntimeError("No data returned for any region.")

    result = pd.concat(frames, ignore_index=True)
    result = result.dropna(subset=["Electricity_Demand_MW"])
    result = result.drop_duplicates(subset=["Region", "Timestamp"])
    result = result.sort_values(["Region", "Timestamp"]).reset_index(drop=True)
    return result[COLUMNS]


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--regions", nargs="+", default=["NYIS"])
    p.add_argument("--start", default="2025-01-01T00")
    p.add_argument("--end", default="2025-12-31T23")
    p.add_argument("--format", choices=["csv", "json"], default="csv")
    p.add_argument("--out", default=None)
    args = p.parse_args()

    df = build_dataset(args.regions, args.start, args.end)
    out = args.out or f"electricity_demand_hourly.{args.format}"

    if args.format == "csv":
        df.to_csv(out, index=False)
    else:
        df.to_json(out, orient="records", indent=2)

    print(f"Saved {len(df)} rows -> {out}")


if __name__ == "__main__":
    main()
