"""Dataset completeness audit and official MoSPI eSankhyiki API / CSV ingestion helper."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Optional
from urllib.parse import urlencode

import httpx
import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from backend.data_pipeline import EXPECTED_COLUMNS

MOSPI_API_BASE = "https://api.mospi.gov.in"

OFFICIAL_12_COICOP_DIVISIONS = {
    "01": "Food and beverages",
    "02": "Paan, tobacco and intoxicants",
    "03": "Clothing and footwear",
    "04": "Housing, water, electricity, gas and other fuels",
    "05": "Furnishings, household equipment and routine household maintenance",
    "06": "Health",
    "07": "Transport",
    "08": "Information and communication",
    "09": "Recreation, sport and culture",
    "10": "Education services",
    "11": "Restaurants and accommodation services",
    "12": "Personal care, social protection and miscellaneous goods and services",
}


def audit_dataset_completeness(master_csv_path: Path | None = None) -> dict[str, Any]:
    """Audit current CPI coverage against full MoSPI benchmark requirements (states, divisions, periods)."""
    src = master_csv_path or (PROJECT_ROOT / "data" / "processed" / "cpi_master.csv")
    if not src.exists():
        return {"error": f"Master dataset not found at {src}"}

    df = pd.read_csv(src, dtype={"code": "string", "canonical_code": "string"})
    present_geos = sorted(df["state"].dropna().unique().tolist())
    present_divs = sorted(df["division"].dropna().unique().tolist())
    present_codes = sorted(df["canonical_code"].dropna().unique().tolist())
    present_periods = sorted(df["period_code"].dropna().unique().tolist())
    present_sectors = sorted(df["sector"].dropna().unique().tolist())

    present_div_prefixes = {
        str(c).split(".")[0] for c in present_codes if "." in str(c) or str(c).isdigit()
    }
    missing_div_codes = [
        {"code": k, "official_label": v}
        for k, v in OFFICIAL_12_COICOP_DIVISIONS.items()
        if k not in present_codes and v not in present_divs and k not in present_div_prefixes
    ]
    required_benchmark_states = ["Kerala", "Karnataka"]
    missing_benchmark_states = [s for s in required_benchmark_states if s not in present_geos]

    return {
        "total_observations": int(len(df)),
        "present_geographies": present_geos,
        "present_sectors": present_sectors,
        "present_divisions": present_divs,
        "present_periods": present_periods,
        "missing_coicop_divisions": missing_div_codes,
        "missing_benchmark_states": missing_benchmark_states,
        "has_all_states_and_uts": len([g for g in present_geos if g != "All India"]) >= 28,
        "has_all_12_divisions": len(missing_div_codes) == 0,
    }


class MoSPICPIClient:
    """Official MoSPI eSankhyiki REST API client (requires user API token or credentials)."""

    def __init__(self, base_url: str = MOSPI_API_BASE, token: Optional[str] = None, timeout: int = 20) -> None:
        self.base_url = base_url.rstrip("/")
        self.token = token or os.environ.get("MOSPI_API_TOKEN")
        self.timeout = timeout

    def login(self, email: str, password: str) -> str:
        """Authenticate against /api/login to obtain a 15-minute bearer token."""
        resp = httpx.post(
            f"{self.base_url}/api/login",
            json={"email": email, "password": password},
            timeout=float(self.timeout),
        )
        resp.raise_for_status()
        payload = resp.json()
        token = payload.get("token") or payload.get("access_token")
        if not token:
            raise RuntimeError("MoSPI login succeeded but returned no access token.")
        self.token = str(token)
        return self.token

    def _http_get_text(self, path: str, params: dict[str, str] | None = None) -> str:
        """Execute HTTP GET via httpx with retries and Windows curl SChannel fallback on TLS resets."""
        full_url = f"{self.base_url}{path}"
        if params:
            full_url = f"{full_url}?{urlencode(params)}"
        headers = {"User-Agent": "Mozilla/5.0"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        last_err: Exception | None = None
        for attempt in range(2):
            try:
                resp = httpx.get(full_url, headers=headers, timeout=float(self.timeout))
                resp.raise_for_status()
                return resp.text
            except Exception as exc:
                last_err = exc
            curl_bin = shutil.which("curl.exe") or shutil.which("curl")
            if curl_bin:
                proc = subprocess.run(
                    [curl_bin, "-s", "-L", "--max-time", str(self.timeout), full_url],
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    check=False,
                )
                if proc.returncode == 0 and proc.stdout.strip():
                    return proc.stdout
                last_err = RuntimeError(f"curl fallback failed (exit {proc.returncode}) for {full_url}")
        assert last_err is not None
        raise last_err

    def check_live_availability(self) -> dict[str, Any]:
        """Probe live MoSPI eSankhyiki metadata and Base 2024 vs Base 2012 availability."""
        out: dict[str, Any] = {"reachable": False}
        try:
            meta = json.loads(self._http_get_text("/api/cpi/getCPIMetadata"))
            out["reachable"] = True
            out["metadata_msg"] = meta.get("msg")
            out["api_time_period"] = (meta.get("data") or [{}])[0].get("time_period")
            out["api_base_period"] = (meta.get("data") or [{}])[0].get("base_period")
        except Exception as exc:
            out["metadata_error"] = str(exc)
        try:
            b2024 = json.loads(
                self._http_get_text("/api/cpi/getCPIIndex", {"Format": "JSON", "limit": "5", "base_year": "2024"})
            )
            out["base_2024_api_records"] = len(b2024.get("data") or [])
            out["base_2024_api_msg"] = b2024.get("msg")
        except Exception as exc:
            out["base_2024_error"] = str(exc)
        try:
            sample_2012 = json.loads(self._http_get_text("/api/cpi/getCPIIndex", {"Format": "JSON", "limit": "2"}))
            out["base_2012_total_records"] = (sample_2012.get("meta_data") or {}).get("totalRecords")
        except Exception as exc:
            out["base_2012_error"] = str(exc)
        return out

    def fetch_cpi_index(
        self,
        *,
        series: str = "Current",
        base_year: str = "2024",
        year: str = "2026",
        month: str = "1,2,3,4,5,6,7,8,9,10",
        sector: str = "Combined,Rural,Urban",
        state: Optional[str] = None,
        response_format: str = "CSV",
    ) -> str:
        """Call GET /api/cpi/getCPIIndex with explicit query parameters."""
        params: dict[str, str] = {
            "Series": series,
            "base_year": base_year,
            "Year": year,
            "Month": month,
            "Sector": sector,
            "Format": response_format,
        }
        if state:
            params["State"] = state
        return self._http_get_text("/api/cpi/getCPIIndex", params=params)


def validate_incoming_csv(csv_path: Path) -> tuple[bool, list[str]]:
    """Verify a newly downloaded MoSPI CSV matches the Layer A pipeline schema."""
    df = pd.read_csv(csv_path, nrows=20)
    cols = set(df.columns.tolist())
    missing = [c for c in EXPECTED_COLUMNS if c not in cols]
    return len(missing) == 0, missing


def main() -> int:
    parser = argparse.ArgumentParser(description="Audit MoSPI CPI dataset coverage or fetch missing official CSVs.")
    parser.add_argument("--audit", action="store_true", help="Print completeness audit JSON.")
    parser.add_argument("--check-live", action="store_true", help="Probe live api.mospi.gov.in metadata & Base 2024 availability.")
    parser.add_argument("--fetch-state", type=str, default=None, help="State name to fetch via MoSPI API.")
    parser.add_argument("--out", type=str, default=None, help="Output CSV path inside data/raw/cpi/.")
    args = parser.parse_args()

    if args.check_live:
        print(json.dumps(MoSPICPIClient().check_live_availability(), indent=2))
        if not args.audit and not args.fetch_state:
            return 0

    if args.audit or not args.fetch_state:
        report = audit_dataset_completeness()
        print(json.dumps(report, indent=2))
        if not args.fetch_state:
            return 0

    token = os.environ.get("MOSPI_API_TOKEN")
    email = os.environ.get("MOSPI_EMAIL")
    password = os.environ.get("MOSPI_PASSWORD")
    client = MoSPICPIClient(token=token)
    if not client.token and email and password:
        client.login(email, password)
    if not client.token:
        print(
            "Error: Set MOSPI_API_TOKEN (or MOSPI_EMAIL + MOSPI_PASSWORD) to fetch complete data from api.mospi.gov.in, "
            "or place CSVs downloaded from https://esankhyiki.mospi.gov.in/ into data/raw/cpi/ and run scripts/run_pipeline.py.",
            file=sys.stderr,
        )
        return 1

    csv_text = client.fetch_cpi_index(state=args.fetch_state)
    out_path = Path(args.out) if args.out else PROJECT_ROOT / "data" / "raw" / "cpi" / f"fetched_{args.fetch_state.lower().replace(' ', '_')}.csv"
    out_path.write_text(csv_text, encoding="utf-8")
    ok, missing_cols = validate_incoming_csv(out_path)
    if not ok:
        print(f"Downloaded CSV missing expected columns: {missing_cols}", file=sys.stderr)
        return 1
    print(f"Saved validated MoSPI CSV to {out_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
