"""Schema checks for the downloaded ArcGIS files and for the exported site data.

The pipeline joins several public ArcGIS layers by field name; a rename (or a truncated download) is
caught here with the file and field named, before model.py runs. build_site.py writes into
site/data.new/ and only swaps it over site/data/ after check_outputs() passes.

    python pipeline/validate.py [site/data]     # check a committed export (CI runs this)

Stdlib only for the CSV headers/rows; the output check reads JSON.
"""
import csv
import gzip
import json
import math
import re
import sys
from datetime import date, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

FIELDS = {
    "sale_history": ["COUNTY", "COUNTY_PIN", "SALE_DATE", "SALE_VALUE"],
    "hennepin": ["PID", "HOUSE_NO", "FRAC_HOUSE_NO", "STREET_NM", "ZIP_CD", "MUNIC_NM", "CONDO_NO", "SALE_DATE",
                 "SALE_PRICE", "SALE_CODE_NAME", "PETITION_REVIEW_IND"],
    "minneapolis": ["ASMTYEAR", "HOUSE_NO", "ADRSTR", "UNITNO", "ZIP1", "ADDRESSFORMATTED", "NEIGHBORHOOD",
                    "ZONING", "PARCELAREA", "X", "Y", "PROPERTYTYPE", "TOTALVALUE", "HOMESTEAD", "NUMBEROFBUILDINGS",
                    "BUILDINGUSE", "YEARBUILT", "BASEMENTAREA", "ABOVEGROUNDAREA", "STORIES", "PRIMARYHEATING",
                    "CONSTRUCTIONTYPE", "EXTERIORWALL", "ROOF", "GARAGESTALLS", "TOTALBEDROOMS", "FIREPLACES",
                    "TOTALBATHROOMS"],
    "ramsey": ["pin", "assessment_year", "street_address_1", "street_address_2", "municipality", "land_use_code",
               "primary_classification", "living_units", "total_market_value", "sumlandsqft", "dwelling_year_built",
               "sumressqftlivingarea", "bedrooms", "full_baths", "half_baths", "latest_sale_date", "sale_price",
               "x_coordinate", "y_coordinate", "ptype"],
    "ramsey_sales": ["ParcelID", "SiteAddress", "UnitNumber", "SiteCityName", "SiteZIP5", "LandUseCode",
                     "LastSaleDate", "SalePrice", "ptype"],
    "ramsey_attrib": ["ParcelID", "SiteAddress", "SiteZIP5", "HomeStyleDescription", "ExteriorWallDescription",
                      "HeatType", "Stories", "LivingAreaSquareFeet", "YearBuilt", "EffectiveYearBuilt",
                      "BasementYN", "GarageYN"],
    "stpaul_permits": ["PIN", "ISSUEDATE", "STATUS", "WORK_TYPE", "EST_VALUE_OF_WORK"],
    "permits": ["APN", "workType", "status", "totalFees", "comments", "issueDate"],
    "inspections": ["APN", "Violation_Case_Number", "Case_Type", "Completed_Date"],
    "rental": ["apn", "tier", "issueDate"],
}
MIN_ROWS = {"sale_history": 1000, "hennepin": 1000, "minneapolis": 1000, "ramsey": 1000, "ramsey_sales": 1000,
            "ramsey_attrib": 1000, "stpaul_permits": 1000, "permits": 100, "inspections": 100, "rental": 100}
DATE_FIELD = {"sale_history": "SALE_DATE", "hennepin": "SALE_DATE", "ramsey": "latest_sale_date",
              "ramsey_sales": "LastSaleDate", "stpaul_permits": "ISSUEDATE", "permits": "issueDate",
              "inspections": "Completed_Date", "rental": "issueDate"}
SHARDS = 16  # build_site.SHARDS / site/app.js shardOf()
SUMMARY_KEYS = {"assessment_year", "value_date", "built", "parcels", "with_context", "training_sales",
                "estimate_month", "backtest", "flag_backtest", "fairness", "live", "fairness_window", "segments"}
SEGMENT_KEYS = {"label", "singular", "city", "type", "parcels", "with_context", "training_sales", "estimate_month",
                "backtest", "flag_backtest", "fairness", "live", "fairness_window"}
BACKTEST_FIELDS = ["test_sales", "model_median_abs_pct_error", "assessor_median_abs_pct_error",
                   "interval_coverage", "likely_range_coverage"]
COMP_KEYS = {"a", "nb", "seg", "v", "ok", "nc", "tier"}
ESTIMATE_KEYS = {"e", "lo", "hi", "lo50", "hi50", "n", "nlo", "nhi", "nlo50", "nhi50", "pct", "cm", "c"}


class SchemaError(RuntimeError):
    """An input or output file is missing a required field, has the wrong shape, or holds implausible values."""


def require(cond: bool, msg: str) -> None:
    if not cond:
        raise SchemaError(msg)


def _files(data: Path, kind: str) -> list[Path]:
    if kind in ("sale_history", "ramsey_sales", "ramsey_attrib", "stpaul_permits", "permits", "inspections", "rental"):
        name = {"sale_history": "sale_history.csv.gz", "ramsey_sales": "ramsey_sales.csv.gz",
                "ramsey_attrib": "ramsey_attrib.csv.gz", "stpaul_permits": "stpaul_permits.csv.gz",
                "permits": "permits_sfd.csv.gz", "inspections": "inspections.csv.gz",
                "rental": "rental_licenses.csv.gz"}[kind]
        return [data / name] if (data / name).exists() else []
    if kind == "hennepin":
        return sorted(data.glob("hennepin_*.csv.gz"))
    if kind == "ramsey":
        return sorted(data.glob("ramsey_[0-9][0-9][0-9][0-9].csv.gz"))
    return sorted(data.glob("minneapolis_*.csv.gz"))


def _read(path: Path):
    return gzip.open(path, "rt", newline="", encoding="utf-8", errors="replace")


def _year(value: str) -> int | None:
    m = re.match(r"(\d{4})", str(value))
    return int(m.group(1)) if m else None


def check_csv(path: Path, kind: str, min_rows: int | None = None) -> int:
    """Header and row sanity for one downloaded CSV: required fields, row count, plausible dates."""
    require(path.exists(), f"{path}: missing; run the fetch step for {kind}")
    with _read(path) as f:
        reader = csv.DictReader(f)
        header = reader.fieldnames or []
        missing = [c for c in FIELDS[kind] if c not in header]
        require(not missing, f"{path}: missing column(s) {missing}; the ArcGIS layer changed its field names")
        date_col = DATE_FIELD.get(kind)
        rows, years = 0, []
        for row in reader:
            rows += 1
            if date_col and len(years) < 20000:
                y = _year(row.get(date_col) or "")
                if y:
                    years.append(y)
    require(rows >= (min_rows or MIN_ROWS[kind]), f"{path}: only {rows} rows (download truncated?)")
    if years:
        this_year = date.today().year
        require(min(years) >= 1900, f"{path}: {date_col} has a year before 1900 ({min(years)})")
        require(max(years) <= this_year + 1, f"{path}: {date_col} has a future year ({max(years)})")
    return rows


def check_inputs(data: Path) -> str:
    """Every file model.py / build_site.py load, checked before the heavy joins."""
    data = Path(data)
    require(data.is_dir(), f"{data}: no downloaded data; run the fetch_*.py steps")
    counts = {}
    for kind in ("sale_history", "hennepin", "minneapolis", "ramsey", "ramsey_sales", "ramsey_attrib",
                 "stpaul_permits", "permits", "inspections", "rental"):
        files = _files(data, kind)
        require(files, f"{data}: no {kind} file ({', '.join(str(x) for x in [f'{kind}_*'])} missing)")
        counts[kind] = sum(check_csv(p, kind) for p in files)
    mpls_years = [int(p.name.split("_")[1][:4]) for p in _files(data, "minneapolis")]
    ramsey_years = [int(p.name.split("_")[1][:4]) for p in _files(data, "ramsey")]
    this_year = date.today().year
    for label, years in (("minneapolis", mpls_years), ("ramsey", ramsey_years)):
        require(max(years) <= this_year + 1, f"{data}: an assessment year file is in the future ({max(years)})")
        require(min(years) >= 1990, f"{data}: implausible assessment year file ({min(years)})")
    require(max(mpls_years) == max(ramsey_years),
            f"{data}: Minneapolis and Ramsey assessment years differ ({sorted(set(mpls_years))} vs {sorted(set(ramsey_years))})")
    return "ok inputs: " + ", ".join(f"{k} {v:,}" for k, v in counts.items())


# ---------- exported site data ----------
def _json(path: Path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise SchemaError(f"{path}: missing") from None
    except json.JSONDecodeError as e:
        raise SchemaError(f"{path}: not valid JSON ({e}); write was truncated") from None


def _num(v, where: str) -> float:
    require(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v),
            f"{where}: expected a finite number, got {v!r}")
    return float(v)


def _rate(v, where: str) -> None:
    require(0 <= _num(v, where) <= 1, f"{where}: {v!r} is not a probability in [0,1]")


def _iso(s, where: str, fmt="%Y-%m-%d") -> None:
    try:
        datetime.strptime(str(s), fmt)
    except ValueError:
        raise SchemaError(f"{where}: expected a date like {fmt}, got {s!r}") from None


def shard_of(addr: str) -> int:
    """Must match build_site.shard_of() and site/app.js shardOf()."""
    return sum(map(ord, addr)) % SHARDS


def check_entry(entry: dict, addr: str, where: str, segs: set[str]) -> None:
    missing = sorted(COMP_KEYS - set(entry))
    require(not missing, f"{where}: {addr!r} is missing {missing}")
    require(entry["seg"] in segs, f"{where}: {addr!r} has unknown segment {entry['seg']!r}")
    require(isinstance(entry["a"], str) and entry["a"], f"{where}: {addr!r} has no address")
    require(0 < _num(entry["v"], f"{where}: {addr!r} value") < 1e9, f"{where}: {addr!r} value is implausible")
    require(isinstance(entry["ok"], bool), f"{where}: {addr!r} 'ok' must be true/false")
    require(_num(entry["nc"], f"{where}: {addr!r} nc") >= 0, f"{where}: {addr!r} negative comp count")
    require(_num(entry["tier"], f"{where}: {addr!r} tier") >= -1, f"{where}: {addr!r} bad comp tier")
    if not entry["ok"]:
        return
    missing = sorted(ESTIMATE_KEYS - set(entry))
    require(not missing, f"{where}: {addr!r} is compared but missing {missing}")
    for k in ("e", "lo", "hi", "lo50", "hi50", "n", "nlo", "nhi", "nlo50", "nhi50", "cm"):
        require(_num(entry[k], f"{where}: {addr!r} {k}") > 0, f"{where}: {addr!r} {k} must be a positive price")
    # The 90% bands are widened to contain the inner ones; the 50% bands are separate quantile models
    # and can occasionally cross, which the page renders as-is.
    require(entry["lo"] <= entry["hi"], f"{where}: {addr!r} January range is inverted")
    require(entry["nlo"] <= entry["nhi"], f"{where}: {addr!r} current range is inverted")
    _rate(entry["pct"], f"{where}: {addr!r} pct")
    comps = entry["c"]
    require(isinstance(comps, list) and 0 < len(comps) <= 8, f"{where}: {addr!r} has {len(comps or [])} comps")
    for c in comps:
        require(isinstance(c, list) and len(c) == 8, f"{where}: {addr!r} comp has the wrong shape")
        _iso(c[1], f"{where}: {addr!r} comp sold month", fmt="%Y-%m")
        require(_num(c[2], f"{where}: {addr!r} comp price") > 0, f"{where}: {addr!r} comp price")
        require(_num(c[3], f"{where}: {addr!r} comp adjusted price") > 0, f"{where}: {addr!r} comp adjusted price")


def _check_stats(block: dict, where: str) -> None:
    """Shared validation for a backtest/fairness/live stats block (top-level or per segment)."""
    bt = block["backtest"]
    require(isinstance(bt, dict) and bt, f"{where}: backtest is empty")
    for y, b in bt.items():
        require(re.fullmatch(r"\d{4}", str(y)), f"{where}: backtest year {y!r}")
        miss = [k for k in BACKTEST_FIELDS if k not in b]
        require(not miss, f"{where}: backtest {y} is missing {miss}")
        require(_num(b["test_sales"], f"{where} backtest {y}: test_sales") > 0, f"{where} backtest {y}: no test sales")
        for k in ("model_median_abs_pct_error", "assessor_median_abs_pct_error"):
            require(0 <= _num(b[k], f"{where} backtest {y}: {k}") <= 1, f"{where} backtest {y}: {k} is not a share")
        for k in ("interval_coverage", "likely_range_coverage"):
            _rate(b[k], f"{where} backtest {y}: {k}")

    flags = block["flag_backtest"]
    require(isinstance(flags, dict) and flags, f"{where}: flag_backtest is empty")
    for y, g in flags.items():
        for k in ("flagged_share_all_parcels", "not_enough_data_share", "flagged_sold_at_or_above_assessed"):
            if g.get(k) is not None:
                _rate(g[k], f"{where} flag_backtest {y}: {k}")

    fair = block["fairness"]
    require(isinstance(fair, dict) and "overall" in fair and "by_price_decile" in fair,
            f"{where}: fairness is missing overall/by_price_decile")
    require(_num(fair["overall"].get("median_ratio"), f"{where}: fairness overall median_ratio") > 0,
            f"{where}: fairness overall median_ratio must be positive")
    require(isinstance(fair["by_price_decile"], list) and len(fair["by_price_decile"]) >= 2,
            f"{where}: fairness by_price_decile is too short")
    for i, g in enumerate(fair["by_price_decile"]):
        require(_num(g.get("median_ratio"), f"{where}: fairness decile {i} median_ratio") > 0,
                f"{where}: fairness decile {i} median_ratio must be positive")
        require(0 < _num(g.get("n"), f"{where}: fairness decile {i} n"), f"{where}: fairness decile {i} has no sales")

    require(isinstance(block["live"], list), f"{where}: live is not a list")
    for m in block["live"]:
        _iso(m.get("month"), f"{where}: live month", fmt="%Y-%m")
        _rate(m.get("range90_coverage"), f"{where}: live {m.get('month')} range90_coverage")
        _rate(m.get("range50_coverage"), f"{where}: live {m.get('month')} range50_coverage")


def check_outputs(out: Path) -> str:
    """Everything site/app.js reads: summary, address index, ZIP shards, neighborhoods."""
    out = Path(out)
    require(out.is_dir(), f"{out}: export directory is missing")
    summary = _json(out / "summary.json")
    missing = sorted(SUMMARY_KEYS - set(summary))
    require(not missing, f"{out / 'summary.json'}: missing key(s) {missing}")
    year = summary["assessment_year"]
    require(isinstance(year, int) and 2000 <= year <= date.today().year + 1,
            f"{out / 'summary.json'}: assessment_year {year!r} is implausible")
    _iso(summary["value_date"], f"{out / 'summary.json'}: value_date")
    _iso(summary["built"], f"{out / 'summary.json'}: built")
    require(summary["built"] >= "2000-01-01", f"{out / 'summary.json'}: built is implausible")
    require(0 < summary["parcels"] and 0 <= summary["with_context"] <= summary["parcels"],
            f"{out / 'summary.json'}: parcels/with_context counts are inconsistent")
    require(summary["training_sales"] > 0, f"{out / 'summary.json'}: no training sales")
    _iso(summary["estimate_month"], f"{out / 'summary.json'}: estimate_month", fmt="%Y-%m")

    _check_stats(summary, f"{out / 'summary.json'}")
    segs = summary["segments"]
    require(isinstance(segs, dict) and segs, f"{out / 'summary.json'}: segments is empty")
    for seg, sd in segs.items():
        miss = sorted(SEGMENT_KEYS - set(sd))
        require(not miss, f"{out / 'summary.json'}: segment {seg} is missing {miss}")
        require(0 < _num(sd["parcels"], f"segment {seg}: parcels"), f"segment {seg}: parcels")
        require(0 <= _num(sd["with_context"], f"segment {seg}: with_context") <= _num(sd["parcels"], f"segment {seg}: parcels"),
                f"segment {seg}: parcels/with_context counts are inconsistent")
        require(_num(sd["training_sales"], f"segment {seg}: training_sales") > 0, f"segment {seg}: no training sales")
        _iso(sd["estimate_month"], f"segment {seg}: estimate_month", fmt="%Y-%m")
        _check_stats(sd, f"segment {seg}")

    index = _json(out / "addresses.json")
    require(isinstance(index, dict) and index, f"{out / 'addresses.json'}: no addresses")
    by_zip: dict[str, dict[int, dict]] = {}
    homes = 0
    for addr, zc in index.items():
        require(isinstance(zc, str) and zc, f"{out / 'addresses.json'}: {addr!r} has no ZIP")
        shard = shard_of(addr)
        if shard not in by_zip.setdefault(zc, {}):
            part = _json(out / "zip" / zc / f"{shard}.json")
            require(isinstance(part, dict), f"{out / 'zip' / zc / f'{shard}.json'}: expected an object")
            by_zip[zc][shard] = part
        part = by_zip[zc][shard]
        require(addr in part, f"{out / 'zip' / zc / f'{shard}.json'}: missing {addr!r} from addresses.json")
    for zc, parts in by_zip.items():
        for shard, part in parts.items():
            for addr, entry in part.items():
                check_entry(entry, addr, f"{out / 'zip' / zc / f'{shard}.json'}", set(segs))
                homes += 1

    hood = _json(out / "neighborhoods.json")
    require(set(hood) >= {"built", "assessment_year", "neighborhoods"},
            f"{out / 'neighborhoods.json'}: expected built/assessment_year/neighborhoods")
    require(isinstance(hood["neighborhoods"], dict) and hood["neighborhoods"],
            f"{out / 'neighborhoods.json'}: no neighborhoods")
    for name, n in hood["neighborhoods"].items():
        for k in ("homes", "compared", "median_ratio", "share_high", "share_low"):
            require(k in n, f"{out / 'neighborhoods.json'}: {name} is missing {k!r}")
        require(0 < n["compared"] <= n["homes"], f"{out / 'neighborhoods.json'}: {name} counts are inconsistent")
        require(_num(n["median_ratio"], f"neighborhood {name}: median_ratio") > 0,
                f"neighborhood {name}: median_ratio must be positive")
        for k in ("share_high", "share_low"):
            _rate(n[k], f"neighborhood {name}: {k}")
    return f"ok: {len(index):,} addresses in {len(by_zip)} ZIPs ({homes:,} homes checked), {len(hood['neighborhoods'])} neighborhoods"


def main(argv=None):
    target = Path((argv or sys.argv[1:] or [str(ROOT / "site" / "data")])[0])
    try:
        print(check_outputs(target))
    except SchemaError as e:
        raise SystemExit(f"FAIL: {e}") from None


if __name__ == "__main__":
    main()
