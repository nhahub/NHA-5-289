import os
import glob
import urllib.parse
from datetime import datetime, timezone
import pandas as pd
from dotenv import load_dotenv
from sqlalchemy import create_engine, text

load_dotenv(override=True)

server = os.getenv("AZURE_SQL_SERVER")
database = os.getenv("AZURE_SQL_DATABASE")
username = os.getenv("AZURE_SQL_USER")
password = os.getenv("AZURE_SQL_PASSWORD")

params = urllib.parse.quote_plus(
    f"DRIVER={{ODBC Driver 18 for SQL Server}};"
    f"SERVER={server};"
    f"DATABASE={database};"
    f"UID={username};"
    f"PWD={password};"
    f"Encrypt=yes;TrustServerCertificate=no;Connection Timeout=90;"
)

engine = create_engine(f"mssql+pyodbc:///?odbc_connect={params}", fast_executemany=True)

files = sorted(glob.glob("data/processed/**/*.parquet", recursive=True))
df = pd.concat([pd.read_parquet(f) for f in files], ignore_index=True)
df["Timestamp"] = pd.to_datetime(df["timestamp_utc"]).dt.tz_localize(None)
df = df.drop_duplicates(subset=["region", "Timestamp"]).sort_values("Timestamp").reset_index(drop=True)

now_utc = datetime.now(timezone.utc).replace(tzinfo=None)

def load_matching_columns(schema_name, table_name, candidate_df):
    with engine.begin() as conn:
        conn.execute(text(f"DELETE FROM [{schema_name}].[{table_name}]"))
        cols_info = conn.execute(text("""
            SELECT COLUMN_NAME
            FROM INFORMATION_SCHEMA.COLUMNS
            WHERE TABLE_SCHEMA = :schema AND TABLE_NAME = :table
              AND COLUMNPROPERTY(object_id(TABLE_SCHEMA + '.' + TABLE_NAME), COLUMN_NAME, 'IsIdentity') = 0
            ORDER BY ORDINAL_POSITION
        """), {"schema": schema_name, "table": table_name}).fetchall()
        
    db_cols = [row[0] for row in cols_info]
    matched_cols = [c for c in db_cols if c in candidate_df.columns]
    
    print(f"Loading {len(candidate_df)} rows into {schema_name}.{table_name} -> columns: {matched_cols}")
    candidate_df[matched_cols].to_sql(
        name=table_name,
        con=engine,
        schema=schema_name,
        if_exists="append",
        index=False,
        chunksize=1000
    )

# 1. تعبئة طبقة RAW
raw_elec_df = pd.DataFrame({
    "ElectricityID": range(1, len(df) + 1),
    "Region": df["region"],
    "Timestamp": df["Timestamp"],
    "Electricity_Demand_MW": df["demand_mwh"],
    "Source": "EIA_API",
    "RawPayload": df.apply(lambda r: f'{{"region":"{r["region"]}","demand_mwh":{r["demand_mwh"]}}}', axis=1),
    "IngestedAt": now_utc,
})

raw_weather_df = pd.DataFrame({
    "WeatherID": range(1, len(df) + 1),
    "Region": df["region"],
    "Timestamp": df["Timestamp"],
    "Temperature": df["temperature_2m"],
    "Source": "OPEN_METEO_API",
    "RawPayload": df.apply(lambda r: f'{{"region":"{r["region"]}","temperature_2m":{r["temperature_2m"]}}}', axis=1),
    "IngestedAt": now_utc,
})

load_matching_columns("RAW", "ELECTRICITY_DATA", raw_elec_df)
load_matching_columns("RAW", "WEATHER_DATA", raw_weather_df)

# 2. سحب الـ IDs الفعلية من RAW وربطها مع STAGING
with engine.connect() as conn:
    raw_elec_ids = pd.read_sql("SELECT ElectricityID, Region, Timestamp FROM RAW.ELECTRICITY_DATA", conn)
    raw_weather_ids = pd.read_sql("SELECT WeatherID, Region, Timestamp FROM RAW.WEATHER_DATA", conn)

stg_elec_df = raw_elec_ids.merge(raw_elec_df.drop(columns=["ElectricityID"]), on=["Region", "Timestamp"])
stg_elec_df["LoadedAt"] = now_utc
stg_elec_df["ProcessedAt"] = now_utc

stg_weather_df = raw_weather_ids.merge(raw_weather_df.drop(columns=["WeatherID"]), on=["Region", "Timestamp"])
stg_weather_df["LoadedAt"] = now_utc
stg_weather_df["ProcessedAt"] = now_utc

load_matching_columns("STAGING", "ELECTRICITY_DATA", stg_elec_df)
load_matching_columns("STAGING", "WEATHER_DATA", stg_weather_df)

print("\nAll RAW and STAGING tables populated successfully!")