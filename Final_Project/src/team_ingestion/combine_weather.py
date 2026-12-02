import os
import pandas as pd

root = "data/processed/weather_historical"
files = []
for folder, _dirs, names in os.walk(root):
    for name in names:
        if name.endswith(".csv"):
            files.append(os.path.join(folder, name))

print("files found:", len(files))
df = pd.concat([pd.read_csv(f) for f in files], ignore_index=True)
df = df.drop_duplicates(subset=["timestamp_utc"]).sort_values("timestamp_utc")
df.to_csv("weather_hourly.csv", index=False)
print(len(df), "rows -> weather_hourly.csv")