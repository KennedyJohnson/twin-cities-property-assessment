"""Unified parcel loaders for Minneapolis and Saint Paul houses, duplexes and condos.

Each segment is one (city, property type) pair and gets its own valuation model and comparable
sales: condos, duplexes and houses trade in different markets, and the two counties publish
different fields. Everything standardized here uses the Minneapolis column names the model and
site builder already expect; fields a city does not publish are NaN (the trees handle missing
values and missing categoricals become "UNKNOWN").

Privacy: only parcel/building/sale fields are read; owner and taxpayer names are never present.
"""
import re
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
MIN_SALE = 50_000

SEGMENTS = {
    "minneapolis_house": {"city": "Minneapolis", "type": "house", "singular": "Minneapolis house",
                          "label": "Minneapolis houses"},
    "minneapolis_duplex": {"city": "Minneapolis", "type": "duplex", "singular": "Minneapolis duplex",
                           "label": "Minneapolis duplexes"},
    "minneapolis_condo": {"city": "Minneapolis", "type": "condo", "singular": "Minneapolis condo",
                          "label": "Minneapolis condos"},
    "saint_paul_house": {"city": "Saint Paul", "type": "house", "singular": "Saint Paul house",
                         "label": "Saint Paul houses"},
    "saint_paul_duplex": {"city": "Saint Paul", "type": "duplex", "singular": "Saint Paul duplex",
                          "label": "Saint Paul duplexes"},
    "saint_paul_condo": {"city": "Saint Paul", "type": "condo", "singular": "Saint Paul condo",
                         "label": "Saint Paul condos"},
}
CITY_PREFIX = {"Minneapolis": "minneapolis", "Saint Paul": "saint_paul"}

SUFFIXES = {"ST", "AVE", "RD", "DR", "PL", "LN", "CT", "BLVD", "TER", "PKWY", "CIR", "WAY", "TRL", "HWY", "PKY"}
DIRECTIONS = {"N", "S", "E", "W", "NE", "SE", "NW", "SW"}


def street_core(s):
    t = str(s).upper().split()
    while t and (t[-1] in SUFFIXES or t[-1] in DIRECTIONS):
        t.pop()
    while t and t[0] in DIRECTIONS:
        t.pop(0)
    return " ".join(t)


def address_key(house_no, street, zip_code):
    num = pd.to_numeric(house_no, errors="coerce").astype("Int64").astype(str)
    zc = pd.to_numeric(zip_code, errors="coerce").astype("Int64").astype(str)
    return num + "|" + street.map(street_core) + "|" + zc


def canon_unit(u):
    s = pd.Series(u, dtype="string").str.upper().str.strip().str.lstrip("#")
    s = s.str.replace(r"[^A-Z0-9]", "", regex=True).str.replace(r"^0+", "", regex=True)
    return s.fillna("")


def loose_unit(u):
    return canon_unit(u).str.replace(r"^[A-Z]+|[A-Z]+$", "", regex=True)


def _digits(s):
    return pd.to_numeric(s.astype("string").str.replace(r"\.0$", "", regex=True)
                         .str.replace(r"\D", "", regex=True), errors="coerce")


def _city_prefix(city):
    return CITY_PREFIX[city]


def _pid_key(city, pid):
    p = _digits(pid)
    return _city_prefix(city) + ":" + p.astype("Int64").astype(str)


def _inside_address(h):
    """County address in the site's display style, e.g. '2959 LINCOLN ST NE'."""
    house = pd.to_numeric(h.HOUSE_NO, errors="coerce").astype("Int64").astype(str)
    frac = h.FRAC_HOUSE_NO.fillna("").astype(str).str.strip() if "FRAC_HOUSE_NO" in h else ""
    addr = (house + " " + frac + " " + h.STREET_NM.astype(str)).str.split().str.join(" ")
    return addr.str.replace(r" ([NS]) ([EW])$", r" \1\2", regex=True)


def _match_minneapolis_units(m, h_all, h_units):
    """Match Minneapolis condo/co-op units to Hennepin parcels.

    Stage 1: canonical address + canonical unit against any county parcel with CONDO_NO.
    Stage 2: same, allowing leading/trailing letters on the unit (R-201 vs 201).
    Stage 3: strict 1:1 address fallback when both sides have exactly one parcel there.
    Returns a Series of county row positions aligned with m.index (-1 = unmatched).
    """
    m = m.assign(_ka=address_key(m.HOUSE_NO, m.ADRSTR, m.ZIP1), _u=canon_unit(m.UNITNO))
    h_units = h_units.assign(_ka=address_key(h_units.HOUSE_NO, h_units.STREET_NM, h_units.ZIP_CD),
                             _u=canon_unit(h_units.CONDO_NO))
    h_all = h_all.assign(_ka=address_key(h_all.HOUSE_NO, h_all.STREET_NM, h_all.ZIP_CD))
    mloose = loose_unit(m.UNITNO)
    result = pd.Series(-1, index=m.index, dtype=int)

    def stage(mcol, hcol, eligible):
        hh = h_units[h_units[hcol].ne("") & h_units._ka.ne("<NA>")]
        hh = hh[~hh.duplicated(["_ka", hcol], keep=False)]
        lookup = pd.Series(hh["_hr"].to_numpy(), index=pd.MultiIndex.from_frame(hh[["_ka", hcol]]))
        keys = pd.MultiIndex.from_arrays([m._ka, m[mcol]])
        vals = lookup.reindex(keys).to_numpy()
        hit = eligible.to_numpy() & ~pd.isna(vals)
        result.loc[hit] = vals[hit].astype(int)

    stage("_u", "_u", pd.Series(True, index=m.index))
    # Stage 2: strip letters from unit labels, only when still unambiguous on both sides.
    h_units["_ulo"] = loose_unit(h_units.CONDO_NO)
    m["_ulo"] = mloose
    stage("_ulo", "_ulo", result.eq(-1) & m._ulo.ne(""))

    # Stage 3: remaining homes whose address occurs exactly once in the city and once in the county.
    rem = m[result.eq(-1)]
    m_counts = rem._ka.value_counts()
    h_counts = h_all._ka.value_counts()
    eligible_keys = m_counts[m_counts.eq(1)].index.intersection(h_counts[h_counts.eq(1)].index)
    hh = h_all[h_all._ka.isin(eligible_keys)]
    lookup = pd.Series(hh._hr.to_numpy(), index=hh._ka.to_numpy())
    vals = lookup.reindex(rem._ka).to_numpy()
    hit = ~pd.isna(vals)
    result.loc[rem.index[hit]] = vals[hit].astype(int)
    return result


def _attach(out, h, idx, cols):
    """Attach county columns from h at row positions idx (-1 for unmatched) to out."""
    idx = pd.Series(np.asarray(idx), index=out.index)
    matched = idx.ge(0)
    safe = idx.clip(lower=0).to_numpy()
    sel = h.iloc[safe].copy()
    sel.index = out.index
    for c in cols:
        if c in ("SALE_DATE",):
            out[c] = pd.to_datetime(sel[c]).where(matched)
        else:
            out[c] = sel[c].where(matched)
    return out


def _load_minneapolis(ptype, asmt_year):
    m = pd.read_csv(DATA / f"minneapolis_{asmt_year}.csv.gz", low_memory=False)
    h = pd.read_csv(sorted(DATA.glob("hennepin_*.csv.gz"))[-1], parse_dates=["SALE_DATE"], low_memory=False)
    h = h[h.MUNIC_NM.astype("string").str.strip().eq("MINNEAPOLIS")].copy()
    h["_hr"] = np.arange(len(h))
    h["key"] = address_key(h.HOUSE_NO, h.STREET_NM, h.ZIP_CD)
    h["county_base"] = _inside_address(h)
    h["county_addr"] = h["county_base"]
    h["PID"] = pd.to_numeric(h.PID, errors="coerce")

    county_cols = ["PID", "SALE_DATE", "SALE_PRICE", "SALE_CODE_NAME", "PETITION_REVIEW_IND", "county_base"]
    city_label = "Minneapolis"
    if ptype in ("house", "duplex"):
        if ptype == "house":
            mask = ((m.PROPERTYTYPE == "RESIDENTIAL 1 UNIT") & (m.BUILDINGUSE == "Single Family House")
                    & (m.NUMBEROFBUILDINGS.fillna(1) == 1)) | (m.PROPERTYTYPE == "RESIDENTIAL 1 UNIT - TOWNHOUSE")
            h_pool = h[h.PR_TYP_NM1.isin(["RESIDENTIAL", "TOWNHOUSE"])]
        else:
            mask = (m.PROPERTYTYPE == "RESIDENTIAL 2 UNITS") & m.BUILDINGUSE.astype("string").str.contains("Duplex", na=False)
            h_pool = h[h.PR_TYP_NM1 == "RESIDENTIAL-TWO UNIT"]
        m = m[mask].copy()
        m["_mkey"] = address_key(m.HOUSE_NO, m.ADRSTR, m.ZIP1)
        # Drop ambiguous addresses (e.g. ADU pairs) on both sides, like the original house join.
        m = m[~m._mkey.duplicated(keep=False)]
        h_seg = h_pool[~h_pool.key.duplicated(keep=False)]
        m["_hr"] = m._mkey.map(pd.Series(h_seg._hr.to_numpy(), index=h_seg.key.to_numpy())).fillna(-1).astype(int)
        m = _attach(m, h, m["_hr"].to_numpy(), county_cols)
        m["matched"] = m._hr.ge(0)
        disp = m.ADDRESSFORMATTED.astype("string").str.upper().str.split().str.join(" ").str.strip()
        m["county_addr"] = m.county_base.where(m.matched, disp)
        m["_search"] = m.county_addr.str.strip()
        m["key"] = m["_search"]
    else:
        mask = m.PROPERTYTYPE.isin(["RESIDENTIAL 1 UNIT - CONDOMINIUM", "RESIDENTIAL 1 UNIT - CO-OP"])
        m = m[mask].copy()
        h_units_all = h[h.CONDO_NO.astype("string").str.strip().ne("").fillna(False)]
        # Display address and canonical unit; city ADDRESSFORMATTED already carries the unit.
        m["_search"] = m.ADDRESSFORMATTED.astype("string").str.upper().str.split().str.join(" ").str.strip()
        m["_search"] = m["_search"].fillna(m.HOUSE_NO.astype("Int64").astype(str) + " " + m.ADRSTR.astype(str))
        m["key"] = m["_search"]
        m = m[~m.key.duplicated(keep=False)]
        idx = pd.Series(np.asarray(_match_minneapolis_units(m, h, h_units_all)), index=m.index)
        # A county PID matched by two city units is ambiguous (e.g. N/S street directions): drop both.
        matched_pid = h["PID"].to_numpy()[idx.clip(lower=0).to_numpy()]
        dup = pd.Series(matched_pid, index=m.index).where(idx.ge(0)).duplicated(keep=False) & idx.ge(0)
        idx = idx.mask(dup, -1)
        m = _attach(m, h, idx, county_cols)
        m["matched"] = pd.Series(np.asarray(idx), index=m.index).ge(0)
        raw_u = h["CONDO_NO"].astype("string").str.strip()
        unit = raw_u.to_numpy()[pd.Series(np.asarray(idx), index=m.index).clip(lower=0).to_numpy()]
        unit = pd.Series(unit, index=m.index).where(m.matched)
        m["county_addr"] = m.county_base + " #" + unit.fillna("").astype(str)
        m["county_addr"] = m.county_addr.str.strip().where(m.matched, m._search)
        m["key"] = m._search
    m["addr"] = m["_search"]
    out = _standardize_minneapolis(m, ptype, asmt_year, county_cols)
    return out


def _standardize_minneapolis(m, ptype, asmt_year, county_cols):
    city = "Minneapolis"
    out = m.copy()
    out["CITY"] = city
    out["PTYPE"] = ptype
    out["SEG"] = f"minneapolis_{ptype}"
    out["NB"] = out.NEIGHBORHOOD
    out["COMMUNITY"] = out.COMMUNITY
    out["ZIP1"] = pd.to_numeric(out.ZIP1, errors="coerce").astype("Int64").astype(str)
    out["PID_KEY"] = _pid_key(city, out.PID)
    unmatched = np.arange(len(out))[~out.matched.to_numpy()]
    if len(unmatched):
        out.loc[out.index[~out.matched], "PID_KEY"] = [f"minneapolis:none-{i}" for i in unmatched]
    out["addr"] = out["key"]
    out["AMATCH"] = out["matched"]
    return out.reset_index(drop=True)


def _load_ramsey(ptype, asmt_year):
    r = pd.read_csv(DATA / f"ramsey_{asmt_year}.csv.gz", low_memory=False)
    sales = pd.read_csv(DATA / "ramsey_sales.csv.gz", low_memory=False,
                        parse_dates=["LastSaleDate"]).drop_duplicates("ParcelID")
    r = r[r.ptype == ptype].copy()
    r["pin_num"] = _digits(r.pin)
    sales["pin_num"] = _digits(sales.ParcelID)
    s = sales[["pin_num", "UnitNumber", "LastSaleDate", "SalePrice"]]
    r = r.merge(s, on="pin_num", how="left")
    att_path = DATA / "ramsey_attrib.csv.gz"
    if att_path.exists():
        att = pd.read_csv(att_path, low_memory=False)
        att["pin_num"] = _digits(att.ParcelID)
        att = att.drop_duplicates("pin_num").set_index("pin_num")
        cols = ["HomeStyleDescription", "ExteriorWallDescription", "HeatType", "TopologyDescription",
                "UtilityDescription", "BasementYN", "GarageYN", "GarageSquareFeet", "RoomTotal", "FamilyRoom",
                "EffectiveYearBuilt", "LivingAreaSquareFeet", "Stories", "BedRoom",
                "YearBuilt", "ParcelFrontage"]
        att = att[[c for c in cols if c in att]].rename(columns={c: f"_att_{c}" for c in cols if c in att})
        r = r.merge(att, left_on="pin_num", right_index=True, how="left")
    # Street address and ZIP from Ramsey's address fields.
    street = r.street_address_1.astype("string").str.upper().str.split().str.join(" ").str.strip()
    zc = r.street_address_2.astype("string").str.extract(r"\b(\d{5})(?:-\d{4})?\b")[0]
    unit = r.UnitNumber.astype("string").str.strip().str.lstrip("#")
    has_unit = unit.notna() & unit.ne("") & unit.ne("<NA>")
    addr = street.copy()
    if ptype == "condo":
        addr = addr.where(~has_unit, addr + " #" + unit)
    r["addr"] = addr.str.strip()
    r["ZIP1"] = zc
    # A pin is the parcel identifier; display key is the address (including unit for condos).
    # Keep only unique addresses so search cannot show the wrong unit.
    r = r[~r.addr.duplicated(keep=False)]
    out = pd.DataFrame(index=r.index)
    out["CITY"] = "Saint Paul"
    out["PTYPE"] = ptype
    out["SEG"] = f"saint_paul_{ptype}"
    district = r.municipality.astype("string").str.replace(r"^\d+\s*-\s*", "", regex=True).str.strip()
    out["NB"] = district
    out["COMMUNITY"] = district
    out["ZIP1"] = r.ZIP1
    out["PID"] = r.pin_num
    out["PID_KEY"] = _pid_key("Saint Paul", r.pin_num)
    out["X"] = pd.to_numeric(r.x_coordinate, errors="coerce")
    out["Y"] = pd.to_numeric(r.y_coordinate, errors="coerce")
    out["TOTALVALUE"] = pd.to_numeric(r.total_market_value, errors="coerce")
    out["ABOVEGROUNDAREA"] = pd.to_numeric(r.sumressqftlivingarea, errors="coerce")
    out["YEARBUILT"] = pd.to_numeric(r.dwelling_year_built, errors="coerce")
    out["TOTALBEDROOMS"] = pd.to_numeric(r.bedrooms, errors="coerce")
    full = pd.to_numeric(r.full_baths, errors="coerce")
    half = pd.to_numeric(r.half_baths, errors="coerce")
    baths = full.fillna(0) + 0.5 * half.fillna(0)
    out["TOTALBATHROOMS"] = baths.where(full.notna() | half.notna())
    land = pd.to_numeric(r.sumlandsqft, errors="coerce")
    acres = pd.to_numeric(r.total_acres, errors="coerce") * 43560
    out["PARCELAREA"] = land.where(land.gt(0), acres.where(acres.gt(0)))
    for c in ("BASEMENTAREA", "STORIES", "GARAGESTALLS", "FIREPLACES", "ZONING",
              "CONSTRUCTIONTYPE", "EXTERIORWALL", "PRIMARYHEATING", "ROOF"):
        out[c] = np.nan
    if "_att_HomeStyleDescription" in r:
        out["HOME_STYLE"] = r["_att_HomeStyleDescription"].astype("string").str.strip()
        out["EXT_WALL_SP"] = r["_att_ExteriorWallDescription"].astype("string").str.strip()
        out["HEAT_TYPE"] = r["_att_HeatType"].astype("string").str.strip()
        out["TOPOLOGY"] = r["_att_TopologyDescription"].astype("string").str.strip()
        out["UTILITY"] = r["_att_UtilityDescription"].astype("string").str.strip()
        out["HAS_BASEMENT"] = r["_att_BasementYN"].astype("string").str.strip().eq("Y").astype(float)
        out["HAS_GARAGE"] = r["_att_GarageYN"].astype("string").str.strip().eq("Y").astype(float)
        out["GARAGE_SQFT"] = pd.to_numeric(r["_att_GarageSquareFeet"], errors="coerce")
        out["ROOMS"] = pd.to_numeric(r["_att_RoomTotal"], errors="coerce")
        out["FAMILY_ROOM"] = pd.to_numeric(r["_att_FamilyRoom"], errors="coerce")
        out["EFFECTIVE_YEAR"] = pd.to_numeric(r["_att_EffectiveYearBuilt"], errors="coerce")
        out["PARCEL_FRONTAGE"] = pd.to_numeric(r["_att_ParcelFrontage"], errors="coerce")
        out["STORIES"] = out["STORIES"].fillna(pd.to_numeric(r["_att_Stories"], errors="coerce"))
        out["ABOVEGROUNDAREA"] = out["ABOVEGROUNDAREA"].fillna(pd.to_numeric(r["_att_LivingAreaSquareFeet"], errors="coerce"))
        out["TOTALBEDROOMS"] = out["TOTALBEDROOMS"].fillna(pd.to_numeric(r["_att_BedRoom"], errors="coerce"))
        out["YEARBUILT"] = out["YEARBUILT"].fillna(pd.to_numeric(r["_att_YearBuilt"], errors="coerce"))
    # Ramsey's current parcel layer carries the latest sale; fall back to the annual file.
    sale_date = r.LastSaleDate.where(r.LastSaleDate.notna(), pd.to_datetime(r.latest_sale_date, errors="coerce"))
    sale_price = pd.to_numeric(r.SalePrice, errors="coerce")
    fallback_price = pd.to_numeric(r.sale_price, errors="coerce")
    out["SALE_DATE"] = pd.to_datetime(sale_date, errors="coerce")
    out["SALE_PRICE"] = sale_price.where(sale_price.notna(), fallback_price)
    out["SALE_CODE_NAME"] = "RECORDED"
    out["PETITION_REVIEW_IND"] = None
    out["matched"] = True
    out["AMATCH"] = True
    out["key"] = r.addr
    out["county_addr"] = r.addr
    out["_search"] = r.addr
    out["addr"] = r.addr
    return out.reset_index(drop=True)


def load(seg, asmt_year):
    """Standardized parcel rows for one segment and assessment year."""
    city, ptype = SEGMENTS[seg]["city"], SEGMENTS[seg]["type"]
    if city == "Minneapolis":
        return _load_minneapolis(ptype, asmt_year)
    return _load_ramsey(ptype, asmt_year)


def all_sales():
    """Every recorded sale in both counties: MetroGIS snapshots plus current county files."""
    frames = []
    hist_path = DATA / "sale_history.csv.gz"
    if hist_path.exists():
        hist = pd.read_csv(hist_path, parse_dates=["SALE_DATE"], low_memory=False)
        county = hist["COUNTY"].astype("string").str.upper() if "COUNTY" in hist else pd.Series("HENNEPIN", index=hist.index)
        for cname, city in [("HENNEPIN", "Minneapolis"), ("RAMSEY", "Saint Paul")]:
            h = hist[county.eq(cname)]
            if len(h):
                frames.append(pd.DataFrame({
                    "pid_key": _pid_key(city, h.COUNTY_PIN), "city": city,
                    "date": h.SALE_DATE, "price": pd.to_numeric(h.SALE_VALUE, errors="coerce"),
                }))
    for path in sorted(DATA.glob("hennepin_*.csv.gz"))[-1:]:
        cur = pd.read_csv(path, parse_dates=["SALE_DATE"], usecols=["PID", "MUNIC_NM", "SALE_DATE", "SALE_PRICE"],
                          low_memory=False)
        cur = cur[cur.MUNIC_NM.astype("string").str.strip().eq("MINNEAPOLIS")]
        frames.append(pd.DataFrame({"pid_key": _pid_key("Minneapolis", cur.PID), "city": "Minneapolis",
                                    "date": cur.SALE_DATE, "price": pd.to_numeric(cur.SALE_PRICE, errors="coerce")}))
    rs_path = DATA / "ramsey_sales.csv.gz"
    if rs_path.exists():
        rs = pd.read_csv(rs_path, parse_dates=["LastSaleDate"], low_memory=False)
        frames.append(pd.DataFrame({"pid_key": _pid_key("Saint Paul", rs.ParcelID), "city": "Saint Paul",
                                    "date": rs.LastSaleDate, "price": pd.to_numeric(rs.SalePrice, errors="coerce")}))
    for path in sorted(DATA.glob("ramsey_[0-9][0-9][0-9][0-9].csv.gz")):
        r = pd.read_csv(path, usecols=["pin", "latest_sale_date", "sale_price"], low_memory=False)
        frames.append(pd.DataFrame({"pid_key": _pid_key("Saint Paul", r.pin), "city": "Saint Paul",
                                    "date": pd.to_datetime(r.latest_sale_date, errors="coerce"),
                                    "price": pd.to_numeric(r.sale_price, errors="coerce")}))
    s = pd.concat(frames, ignore_index=True).dropna(subset=["pid_key", "date", "price"])
    s = s[s.price >= MIN_SALE]
    s["month"] = s.date.dt.to_period("M")
    return s.drop_duplicates(["pid_key", "month"])


if __name__ == "__main__":
    for seg in SEGMENTS:
        df = load(seg, 2026)
        print(f"{seg}: {len(df):,} parcels, matched {int(df.matched.sum()):,}, sales {int(df.SALE_PRICE.notna().sum()):,}")
