# Twiggy Genie Dataset (`dataset/twiggy_genie_v1/`)

The raw competition dataset files (`restaurants.json`, `dishes.json`, `intents.json`, and CSVs) are **intentionally excluded from Git** because redistribution permission is not confirmed.

## Reproducible Official Download & Validation

From the repository root:

```powershell
# Automated download, zip-slip check, and exact count validation (120 / 3,000 / 40)
backend\.venv\Scripts\python.exe -m scripts.fetch_dataset
```

Or on Linux / macOS / Docker:

```bash
cd backend
python -m scripts.fetch_dataset
```

Manual download (official competition URL):

```powershell
Invoke-WebRequest -Uri "https://d2ufls9ug2ki79.cloudfront.net/uploaded/1797832421911-twiggy_genie_v1.zip" -OutFile twiggy_genie_v1.zip
Expand-Archive -Path twiggy_genie_v1.zip -DestinationPath dataset -Force
```

## Idempotent Database Seeding

```bash
cd backend
alembic upgrade head
python -m scripts.seed
```

Expected counts: **120 restaurants** (`R001`–`R120`), **3,000 dishes** (`D0001`–`D3000`), **40 sample intents** (`intents.json`).
