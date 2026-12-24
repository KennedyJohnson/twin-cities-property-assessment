"""Schema checks: a minimal valid export and download pass, each corruption fails with a clear message.

Run: cd pipeline && python -m unittest test_validate -v
"""
import gzip
import json
import shutil
import tempfile
import unittest
from pathlib import Path

import validate

ADDR = "100 TEST ST"


def entry(**over):
    e = {"a": ADDR, "nb": "DOWNTOWN WEST", "seg": "minneapolis_house", "v": 400_000, "sqft": 1600, "yb": 1920,
         "bd": 3, "ba": 1.5, "ok": True, "nc": 6, "tier": 0, "e": 390_000, "lo": 350_000, "hi": 430_000, "lo50": 370_000,
         "hi50": 410_000, "n": 400_000, "nlo": 360_000, "nhi": 440_000, "nlo50": 380_000, "nhi50": 420_000,
         "pct": 0.5, "cm": 395_000,
         "c": [[ADDR + " A", "2025-06", 380_000, 390_000, 1500, 1925, 3, 1.5]]}
    e.update(over)
    return e


def segment(**over):
    b = {"2026": {"train_sales": 9000, "test_sales": 1000, "model_median_abs_pct_error": 0.09,
                  "model_median_ratio": 1.0, "assessor_median_ratio": 0.89,
                  "assessor_median_abs_pct_error": 0.14, "interval_coverage": 0.89,
                  "likely_range_coverage": 0.5}}
    f = {"overall": {"median_ratio": 0.92}, "trimmed": 10,
         "by_price_decile": [{"median_ratio": 0.9, "n": 100}, {"median_ratio": 0.95, "n": 100}]}
    s = {"label": "Minneapolis houses", "singular": "Minneapolis house", "city": "Minneapolis", "type": "house",
         "parcels": 1, "with_context": 1, "training_sales": 10_000, "estimate_month": "2026-12",
         "backtest": b,
         "flag_backtest": {"2026": {"flagged_share_all_parcels": 0.1, "not_enough_data_share": 0.2,
                                    "flagged_sold_at_or_above_assessed": 0.4}},
         "fairness": f,
         "live": [{"month": "2026-10", "sales": 50, "range90_coverage": 0.9, "range50_coverage": 0.5,
                   "median_abs_pct_error": 0.08, "median_ratio": 0.99}],
         "fairness_window": "sales Jan 2026–Oct 2026"}
    s.update(over)
    return s


def summary(**over):
    seg = segment()
    s = {"assessment_year": 2026, "value_date": "2026-01-01", "built": "2026-12-04", "parcels": 1,
         "with_context": 1, "training_sales": 10_000, "estimate_month": "2026-12",
         "backtest": seg["backtest"], "flag_backtest": seg["flag_backtest"], "fairness": seg["fairness"],
         "live": seg["live"], "fairness_window": seg["fairness_window"],
         "segments": {"minneapolis_house": seg}}
    s.update(over)
    return s


def write_export(root: Path, summary_doc: dict | None = None, **over) -> Path:
    out = root / "data"
    (out / "zip" / "55403").mkdir(parents=True)
    for s in range(validate.SHARDS):
        (out / "zip" / "55403" / f"{s}.json").write_text("{}")
    (out / "zip" / "55403" / f"{validate.shard_of(ADDR)}.json").write_text(
        json.dumps({ADDR: over.pop("entry", entry())}))
    (out / "addresses.json").write_text(json.dumps({ADDR: "55403"}))
    (out / "summary.json").write_text(json.dumps(summary_doc or summary(**over)))
    (out / "neighborhoods.json").write_text(json.dumps({
        "built": "2026-12-04", "assessment_year": 2026,
        "neighborhoods": {"DOWNTOWN WEST": {"homes": 1, "compared": 1, "median_ratio": 0.92,
                                            "share_high": 0.1, "share_low": 0.2}}}))
    return out


def write_csv(path: Path, header, rows):
    with gzip.open(path, "wt", newline="") as f:
        f.write(",".join(header) + "\n")
        for r in rows:
            f.write(",".join(map(str, r)) + "\n")


def write_inputs(root: Path) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    for kind, fields in validate.FIELDS.items():
        if kind == "hennepin":
            path = root / "hennepin_202612.csv.gz"
        elif kind == "minneapolis":
            path = root / "minneapolis_2026.csv.gz"
        elif kind == "ramsey":
            path = root / "ramsey_2026.csv.gz"
        else:
            path = root / {"sale_history": "sale_history.csv.gz", "ramsey_sales": "ramsey_sales.csv.gz",
                           "ramsey_attrib": "ramsey_attrib.csv.gz", "stpaul_permits": "stpaul_permits.csv.gz",
                           "permits": "permits_sfd.csv.gz", "inspections": "inspections.csv.gz",
                           "rental": "rental_licenses.csv.gz"}[kind]
        date_field = validate.DATE_FIELD.get(kind)
        n = validate.MIN_ROWS[kind]
        rows = []
        for i in range(n):
            row = ["1"] * len(fields)
            if date_field:
                row[fields.index(date_field)] = "2025-06-01"
            rows.append(row)
        write_csv(path, fields, rows)
    return root


class OutputChecks(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def assertFails(self, needle, **over):
        out = write_export(self.tmp, **over)
        with self.assertRaises(validate.SchemaError) as ctx:
            validate.check_outputs(out)
        self.assertIn(needle, str(ctx.exception))

    def test_valid_export_passes(self):
        self.assertTrue(validate.check_outputs(write_export(self.tmp)).startswith("ok: "))

    def test_missing_summary_key_fails(self):
        out = write_export(self.tmp)
        s = json.loads((out / "summary.json").read_text())
        del s["assessment_year"]
        (out / "summary.json").write_text(json.dumps(s))
        with self.assertRaises(validate.SchemaError) as ctx:
            validate.check_outputs(out)
        self.assertIn("assessment_year", str(ctx.exception))

    def test_truncated_summary_fails(self):
        out = write_export(self.tmp)
        text = (out / "summary.json").read_text()
        (out / "summary.json").write_text(text[: len(text) // 2])
        with self.assertRaises(validate.SchemaError) as ctx:
            validate.check_outputs(out)
        self.assertIn("not valid JSON", str(ctx.exception))

    def test_coverage_above_one_fails(self):
        s = summary()
        s["backtest"]["2026"]["interval_coverage"] = 1.4
        self.assertFails("interval_coverage", summary_doc=s)

    def test_address_missing_from_its_shard_fails(self):
        out = write_export(self.tmp)
        (out / "zip" / "55403" / f"{validate.shard_of(ADDR)}.json").write_text("{}")
        with self.assertRaises(validate.SchemaError) as ctx:
            validate.check_outputs(out)
        self.assertIn("missing", str(ctx.exception))

    def test_entry_missing_estimate_fails(self):
        e = entry()
        del e["hi50"]
        self.assertFails("hi50", entry=e)

    def test_inverted_range_fails(self):
        self.assertFails("inverted", entry=entry(lo=500_000, hi=400_000))

    def test_neighborhood_counts_fail(self):
        out = write_export(self.tmp)
        n = json.loads((out / "neighborhoods.json").read_text())
        n["neighborhoods"]["DOWNTOWN WEST"]["compared"] = 5  # more compared than exist
        (out / "neighborhoods.json").write_text(json.dumps(n))
        with self.assertRaises(validate.SchemaError) as ctx:
            validate.check_outputs(out)
        self.assertIn("inconsistent", str(ctx.exception))


    def test_unknown_entry_segment_fails(self):
        self.assertFails("unknown segment", entry=entry(seg="minneapolis_boat"))

    def test_empty_segments_fails(self):
        self.assertFails("segments is empty", summary_doc=summary(segments={}))


class InputChecks(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()) / "data"

    def tearDown(self):
        shutil.rmtree(self.tmp.parent)

    def test_valid_downloads_pass(self):
        self.assertTrue(validate.check_inputs(write_inputs(self.tmp)).startswith("ok inputs: "))

    def test_renamed_arcgis_field_fails(self):
        write_inputs(self.tmp)
        path = self.tmp / "minneapolis_2026.csv.gz"
        rows = []
        with gzip.open(path, "rt") as f:
            header = f.readline().strip().split(",")
            rows = f.read().splitlines()
        header[header.index("PARCELAREA")] = "PARCEL_AREA"
        with gzip.open(path, "wt") as f:
            f.write(",".join(header) + "\n" + "\n".join(rows) + "\n")
        with self.assertRaises(validate.SchemaError) as ctx:
            validate.check_inputs(self.tmp)
        self.assertIn("PARCELAREA", str(ctx.exception))

    def test_truncated_download_fails(self):
        write_inputs(self.tmp)
        path = self.tmp / "hennepin_202612.csv.gz"
        fields = validate.FIELDS["hennepin"]
        write_csv(path, fields, [["1"] * len(fields)] * 3)
        with self.assertRaises(validate.SchemaError) as ctx:
            validate.check_inputs(self.tmp)
        self.assertIn("truncated", str(ctx.exception))


class SegmentHelpers(unittest.TestCase):
    def test_six_city_type_segments(self):
        import segments
        self.assertEqual(set(segments.SEGMENTS), {
            "minneapolis_house", "minneapolis_duplex", "minneapolis_condo",
            "saint_paul_house", "saint_paul_duplex", "saint_paul_condo"})

    def test_unit_canonicalization_matches_condo_labels(self):
        import segments
        self.assertEqual(segments.canon_unit(["#202", "1-A", "001", "R-201"]).tolist(), ["202", "1A", "1", "R201"])
        self.assertEqual(segments.loose_unit(["R-201", "E101", "1A"]).tolist(), ["201", "101", "1"])

    def test_street_core_drops_suffixes_and_directions(self):
        import segments
        self.assertEqual(segments.street_core("W BDE MAKA SKA PKWY"), "BDE MAKA SKA")
        self.assertEqual(segments.street_core("3RD AVE S"), "3RD")
        self.assertEqual(segments.street_core("LINCOLN ST NE"), "LINCOLN")


class AtomicPublish(unittest.TestCase):
    def test_swaps_and_clears_staging(self):
        import atomic

        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            stage, dest = tmp / "stage", tmp / "dest"
            (stage / "zip" / "55403").mkdir(parents=True)
            (dest / "zip" / "55403").mkdir(parents=True)
            (dest / "keep.json").write_text("old")
            (dest / "zip" / "55403" / "0.json").write_text("stale")
            (stage / "keep.json").write_text("new")
            (stage / "zip" / "55403" / "0.json").write_text("{}")
            atomic.publish(stage, dest)
            self.assertEqual((dest / "keep.json").read_text(), "new")
            self.assertEqual((dest / "zip" / "55403" / "0.json").read_text(), "{}")
            self.assertFalse(stage.exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
