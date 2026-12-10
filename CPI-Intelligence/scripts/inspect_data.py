import pandas as pd
from pathlib import Path

DATA_FOLDER = Path("data/raw/cpi")
if not DATA_FOLDER.exists():
    DATA_FOLDER = Path(__file__).resolve().parent.parent / "data" / "raw" / "cpi"

csv_files = sorted(DATA_FOLDER.glob("*.csv"))

print(f"\nTotal CSV files found: {len(csv_files)}")

for file in csv_files:
    print("\n" + "=" * 70)
    print(f"FILE: {file.name}")
    print("=" * 70)
    try:
        df = pd.read_csv(file)
        print("\nShape:", df.shape)
        print("\nColumns:")
        print(df.columns.tolist())
        print("\nData types:")
        print(df.dtypes)
        print("\nFirst 5 records:")
        print(df.head())
        print("\nMissing values:")
        print(df.isnull().sum())
        print("\nDuplicate rows:", df.duplicated().sum())

        # Domain checks (Step 4)
        for col in ["state", "sector", "division", "year", "month"]:
            if col in df.columns:
                print(f"\nUnique {col}: {df[col].dropna().unique().tolist()}")
    except Exception as e:
        print("Error reading file:", e)
