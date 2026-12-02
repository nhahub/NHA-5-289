import os
import urllib.parse
from datetime import datetime, timezone
import requests
import pandas as pd
from dotenv import load_dotenv
from sqlalchemy import create_engine, text
from sklearn.ensemble import RandomForestRegressor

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

def add_time_features(df, ts_col):
    dt = pd.to_datetime(df[ts_col])
    return pd.DataFrame({
        "Temperature": df["Temperature"].astype(float),
        "hour": dt.dt.hour,
        "day_of_week": dt.dt.dayofweek,
        "month": dt.dt.month,
        "is_weekend": (dt.dt.dayofweek >= 5).astype(int)
    })

# 1. سحب الداتا التاريخية من ANALYTICS.ELECTRICITY_WEATHER لتدريب الموديل
print("1. Fetching historical data from Azure SQL...")
with engine.connect() as conn:
    hist_df = pd.read_sql("""
        SELECT Region, Timestamp, Electricity_Demand_MW, Temperature
        FROM ANALYTICS.ELECTRICITY_WEATHER
        WHERE Electricity_Demand_MW IS NOT NULL AND Temperature IS NOT NULL
    """, conn)

X_train = add_time_features(hist_df, "Timestamp")
y_train = hist_df["Electricity_Demand_MW"].astype(float)

print(f"2. Training Random Forest model on {len(hist_df)} hourly records...")
model = RandomForestRegressor(n_estimators=100, random_state=42, n_jobs=-1)
model.fit(X_train, y_train)

# 3. سحب توقعات الطقس لـ 7 أيام قدام من Open-Meteo API (NYIS - New York)
print("3. Fetching 7-day weather forecast from Open-Meteo API...")
url = (
    "https://api.open-meteo.com/v1/forecast"
    "?latitude=40.7128&longitude=-74.0060"
    "&hourly=temperature_2m"
    "&forecast_days=7&timezone=UTC"
)
resp = requests.get(url, timeout=30)
resp.raise_for_status()
hourly = resp.json()["hourly"]

forecast_df = pd.DataFrame({
    "Region": "NYIS",
    "Target_Timestamp": pd.to_datetime(hourly["time"]),
    "Temperature": hourly["temperature_2m"]
})

# 4. توقع استهلاك الكهرباء للساعات القادمة
X_future = add_time_features(forecast_df, "Target_Timestamp")
preds = model.predict(X_future)

now_utc = datetime.now(timezone.utc).replace(tzinfo=None)
upload_forecast = pd.DataFrame({
    "Region": forecast_df["Region"],
    "Target_Timestamp": forecast_df["Target_Timestamp"],
    "Forecast_Temperature": forecast_df["Temperature"].round(2),
    "Predicted_Demand_MW": preds.round(2),
    "Model_Version": "RF_v1_WeatherTime",
    "CreatedAt": now_utc
})

# 5. حفظ التوقعات في Azure SQL
print(f"4. Uploading {len(upload_forecast)} forecast rows to ANALYTICS.DEMAND_FORECAST...")
with engine.begin() as conn:
    conn.execute(text("DELETE FROM ANALYTICS.DEMAND_FORECAST"))

upload_forecast.to_sql(
    name="DEMAND_FORECAST",
    con=engine,
    schema="ANALYTICS",
    if_exists="append",
    index=False,
    chunksize=500
)

print("\nForecast pipeline completed successfully! Sample predictions:")
print(upload_forecast.head(5).to_string(index=False))