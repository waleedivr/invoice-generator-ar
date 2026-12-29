#!/usr/bin/env python3
"""Tests for the invoice generator.

Run with:  python3 -m unittest discover -s tests -v
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import invoice_generator as ig  # noqa: E402


def run(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, *args], cwd=ROOT, capture_output=True, text=True, check=False)


class TotalsTest(unittest.TestCase):
    def setUp(self):
        self.invoice = ig.load_invoice(ROOT / "sample_invoice.json")
        self.totals = ig.compute_totals(self.invoice)

    def test_subtotal_and_discount(self):
        self.assertAlmostEqual(self.totals["subtotal"], 114_000.0)
        self.assertAlmostEqual(self.totals["discount_total"], 1_800.0)

    def test_vat_and_total(self):
        self.assertAlmostEqual(self.totals["vat"], 15_708.0)
        self.assertAlmostEqual(self.totals["total"], 127_908.0)

    def test_line_discount_applied(self):
        workshop = self.totals["lines"][2]
        self.assertAlmostEqual(workshop["gross"], 18_000.0)
        self.assertAlmostEqual(workshop["discount"], 1_800.0)
        self.assertAlmostEqual(workshop["net"], 16_200.0)


class RenderTest(unittest.TestCase):
    def test_pdf_is_written(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "invoice.pdf"
            result = run("invoice_generator.py", "--input", "sample_invoice.json", "--out", str(target))
            self.assertEqual(result.returncode, 0, result.stderr)
            data = target.read_bytes()
            self.assertTrue(data.startswith(b"%PDF"))
            self.assertGreater(len(data), 20_000)
            self.assertGreaterEqual(data.count(b"/Type /Page"), 1)

    def test_all_languages_render(self):
        with tempfile.TemporaryDirectory() as tmp:
            for lang in ("ar", "en", "both"):
                target = Path(tmp) / f"invoice_{lang}.pdf"
                result = run("invoice_generator.py", "--input", "sample_invoice.json", "--out", str(target), "--lang", lang)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertTrue(target.exists(), lang)

    def test_arabic_digits(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "digits.pdf"
            result = run("invoice_generator.py", "--input", "sample_invoice.json", "--out", str(target), "--arabic-digits")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue(target.exists())


class ValidationTest(unittest.TestCase):
    def test_missing_items_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            broken = Path(tmp) / "broken.json"
            broken.write_text(json.dumps({"invoice_number": "X-1", "seller": {"name_en": "A"}, "client": {"name_en": "B"}, "items": []}), encoding="utf-8")
            result = run("invoice_generator.py", "--input", str(broken), "--out", str(Path(tmp) / "x.pdf"))
            self.assertEqual(result.returncode, 2)
            self.assertIn("items", result.stderr)

    def test_invalid_json_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            broken = Path(tmp) / "broken.json"
            broken.write_text("{not json", encoding="utf-8")
            result = run("invoice_generator.py", "--input", str(broken), "--out", str(Path(tmp) / "x.pdf"))
            self.assertEqual(result.returncode, 2)
            self.assertIn("invalid JSON", result.stderr)


class HelperTest(unittest.TestCase):
    def test_digits_conversion_keeps_order(self):
        generator = ig.InvoicePDF.__new__(ig.InvoicePDF)
        generator.arabic_digits = True
        generator.rtl = True
        self.assertEqual(generator.local("512-884-190"), "٥١٢-٨٨٤-١٩٠")

    def test_arabic_detection_ignores_digits(self):
        self.assertTrue(ig.has_arabic("فاتورة"))
        self.assertFalse(ig.has_arabic("512-884-190"))


if __name__ == "__main__":
    unittest.main()
