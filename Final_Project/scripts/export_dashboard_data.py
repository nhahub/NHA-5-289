import os
import json
import pyodbc
import pandas as pd
from dotenv import load_dotenv

load_dotenv()

conn_str = (
    f"DRIVER={{ODBC Driver 18 for SQL Server}};"
    f"SERVER={os.getenv('AZURE_SQL_SERVER', 'electricity-monitor-sql.database.windows.net')};"
    f"DATABASE={os.getenv('AZURE_SQL_DATABASE', 'ElectricityDW')};"
    f"UID={os.getenv('AZURE_SQL_USER', 'sqladmin')};"
    f"PWD={os.getenv('AZURE_SQL_PASSWORD')};"
    f"Encrypt=yes;TrustServerCertificate=no;Connection Timeout=30;"
)

print("Connecting to Azure SQL (ElectricityDW)...")
conn = pyodbc.connect(conn_str)

# 1. سحب آخر 168 ساعة تاريخية (7 أيام) + ملخص إحصائي للـ 8760 ساعة
hist_query = """
SELECT TOP 168 
    CONVERT(VARCHAR(19), Timestamp, 120) AS timestamp,
    ROUND(Electricity_Demand_MW, 2) AS demand,
    ROUND(Temperature, 2) AS temp
FROM ANALYTICS.ELECTRICITY_WEATHER
ORDER BY Timestamp DESC
"""
df_hist = pd.read_sql(hist_query, conn).iloc[::-1]  # ترتيب تصاعدي زمنياً

stats_query = """
SELECT 
    ROUND(AVG(Electricity_Demand_MW), 1) AS avg_demand,
    ROUND(MAX(Electricity_Demand_MW), 1) AS peak_demand,
    ROUND(AVG(Temperature), 1) AS avg_temp,
    COUNT(*) AS total_rows
FROM ANALYTICS.ELECTRICITY_WEATHER
"""
df_stats = pd.read_sql(stats_query, conn)

# 2. سحب توقعات الـ 7 أيام القادمة (168 ساعة)
forecast_query = """
SELECT 
    CONVERT(VARCHAR(19), Target_Timestamp, 120) AS timestamp,
    ROUND(Predicted_Demand_MW, 2) AS predicted_demand,
    ROUND(Forecast_Temperature, 2) AS forecast_temp
FROM ANALYTICS.DEMAND_FORECAST
ORDER BY Target_Timestamp ASC
"""
df_forecast = pd.read_sql(forecast_query, conn)

# 3. متوسط الاستهلاك لكل ساعة في اليوم (0 - 23)
hourly_query = """
SELECT 
    DATEPART(HOUR, Timestamp) AS hour_of_day,
    ROUND(AVG(Electricity_Demand_MW), 1) AS avg_demand
FROM ANALYTICS.ELECTRICITY_WEATHER
GROUP BY DATEPART(HOUR, Timestamp)
ORDER BY hour_of_day ASC
"""
df_hourly = pd.read_sql(hourly_query, conn)

conn.close()

dashboard_payload = {
    "stats": df_stats.to_dict(orient="records")[0],
    "historical": df_hist.to_dict(orient="records"),
    "forecast": df_forecast.to_dict(orient="records"),
    "hourly_profile": df_hourly.to_dict(orient="records")
}

os.makedirs("dashboard", exist_ok=True)
output_path = os.path.join("dashboard", "dashboard_data.js")

with open(output_path, "w", encoding="utf-8") as f:
    f.write(f"window.LIVE_ELECTRICITY_DATA = {json.dumps(dashboard_payload, indent=2)};\n")

print(f"✅ Exported live Azure SQL data successfully to {output_path}!")