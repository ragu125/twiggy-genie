"""Download and validate the official Twiggy Genie v1 dataset without committing it to Git."""

from __future__ import annotations

import json
import os
import tempfile
import urllib.request
import zipfile
from pathlib import Path

from app.core.config import get_settings

OFFICIAL_DATASET_URL = (
    "https://d2ufls9ug2ki79.cloudfront.net/uploaded/1797832421911-twiggy_genie_v1.zip"
)
EXPECTED_RESTAURANTS = 120
EXPECTED_DISHES = 3000
EXPECTED_INTENTS = 40


def _validate_dataset_dir(dataset_dir: Path) -> tuple[int, int, int] | None:
    r_path = dataset_dir / "restaurants.json"
    d_path = dataset_dir / "dishes.json"
    i_path = dataset_dir / "intents.json"
    if not (r_path.exists() and d_path.exists() and i_path.exists()):
        return None
    restaurants = json.loads(r_path.read_text(encoding="utf-8"))
    dishes = json.loads(d_path.read_text(encoding="utf-8"))
    intents = json.loads(i_path.read_text(encoding="utf-8"))
    if (
        len(restaurants) != EXPECTED_RESTAURANTS
        or len(dishes) != EXPECTED_DISHES
        or len(intents) != EXPECTED_INTENTS
    ):
        raise ValueError(
            f"Dataset validation failed: got restaurants={len(restaurants)}, "
            f"dishes={len(dishes)}, intents={len(intents)} "
            f"(expected {EXPECTED_RESTAURANTS}/{EXPECTED_DISHES}/{EXPECTED_INTENTS})."
        )
    return len(restaurants), len(dishes), len(intents)


def _safe_extract(zf: zipfile.ZipFile, dest: Path) -> None:
    dest_resolved = dest.resolve()
    for member in zf.infolist():
        target = (dest_resolved / member.filename).resolve()
        if not str(target).startswith(str(dest_resolved) + os.sep) and target != dest_resolved:
            raise ValueError(f"Unsafe archive entry blocked: {member.filename}")
    zf.extractall(dest_resolved)


def fetch_and_validate_dataset(
    dataset_dir: Path | None = None,
    download_url: str | None = None,
) -> Path:
    settings = get_settings()
    target_dir = (dataset_dir or settings.dataset_path).resolve()
    existing = _validate_dataset_dir(target_dir)
    if existing is not None:
        r_cnt, d_cnt, i_cnt = existing
        print(
            json.dumps(
                {
                    "status": "already_present",
                    "restaurants": r_cnt,
                    "dishes": d_cnt,
                    "intents": i_cnt,
                }
            )
        )
        return target_dir

    url = (download_url or os.getenv("DATASET_DOWNLOAD_URL") or OFFICIAL_DATASET_URL).strip()
    if not url.startswith("https://"):
        raise ValueError("DATASET_DOWNLOAD_URL must use HTTPS.")

    extract_root = target_dir.parent
    extract_root.mkdir(parents=True, exist_ok=True)

    with tempfile.NamedTemporaryFile(suffix=".zip", delete=False) as tmp:
        tmp_path = Path(tmp.name)
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "twiggy-genie-fetcher/1.0"})
        with urllib.request.urlopen(req, timeout=60) as resp, tmp_path.open("wb") as out:
            out.write(resp.read())
        with zipfile.ZipFile(tmp_path, "r") as zf:
            _safe_extract(zf, extract_root)
    finally:
        if tmp_path.exists():
            tmp_path.unlink()

    counts = _validate_dataset_dir(target_dir)
    if counts is None:
        raise FileNotFoundError(
            f"Expected dataset files missing after extracting to {target_dir}."
        )
    r_cnt, d_cnt, i_cnt = counts
    print(
        json.dumps(
            {
                "status": "downloaded_and_validated",
                "restaurants": r_cnt,
                "dishes": d_cnt,
                "intents": i_cnt,
            }
        )
    )
    return target_dir


def main() -> None:
    fetch_and_validate_dataset()


if __name__ == "__main__":
    main()
