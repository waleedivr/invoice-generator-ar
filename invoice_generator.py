#!/usr/bin/env python3
"""Generate a bilingual Arabic/English PDF invoice from a JSON file.

Arabic text is reshaped and bidi-ordered before it reaches the PDF, so the
output renders correctly in any reader. Right-to-left layout is used for
Arabic and mixed invoices; English invoices use a left-to-right layout.

Example
-------
    python3 invoice_generator.py --input sample_invoice.json --out invoice.pdf
    python3 invoice_generator.py --input sample_invoice.json --lang both --arabic-digits
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date, datetime
from pathlib import Path

import arabic_reshaper
from bidi.algorithm import get_display
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

PAGE_W, PAGE_H = A4
MARGIN = 40
CONTENT_W = PAGE_W - 2 * MARGIN
BOTTOM_LIMIT = 76

NAVY = colors.HexColor("#12283F")
ACCENT = colors.HexColor("#0F7B6C")
LIGHT = colors.HexColor("#F1F5F8")
GREY = colors.HexColor("#5A6B7B")
LINE = colors.HexColor("#D3DDE5")
WHITE = colors.white

FONT_REG = "Amiri"
FONT_BOLD = "Amiri-Bold"

ARABIC_DIGITS = str.maketrans("0123456789", "٠١٢٣٤٥٦٧٨٩")
CURRENCY_AR = {"EGP": "ج.م", "USD": "$", "SAR": "ر.س", "AED": "د.إ", "EUR": "€", "GBP": "£", "KWD": "د.ك"}

LABELS = {
    "invoice": ("فاتورة", "INVOICE"),
    "invoice_no": ("رقم الفاتورة", "Invoice no"),
    "issue_date": ("تاريخ الإصدار", "Issue date"),
    "due_date": ("تاريخ الاستحقاق", "Due date"),
    "bill_to": ("فاتورة إلى", "Bill to"),
    "from": ("من", "From"),
    "tax_id": ("الرقم الضريبي", "Tax ID"),
    "phone": ("هاتف", "Phone"),
    "email": ("بريد إلكتروني", "Email"),
    "desc": ("الوصف", "Description"),
    "qty": ("الكمية", "Qty"),
    "price": ("سعر الوحدة", "Unit price"),
    "disc": ("خصم", "Disc."),
    "line_total": ("الإجمالي", "Amount"),
    "subtotal": ("الإجمالي قبل الضريبة", "Subtotal"),
    "discount": ("إجمالي الخصم", "Discount"),
    "vat": ("ضريبة القيمة المضافة", "VAT"),
    "total": ("الإجمالي المستحق", "Total due"),
    "notes": ("ملاحظات", "Notes"),
    "terms": ("شروط الدفع", "Payment terms"),
    "bank": ("بيانات البنك", "Bank details"),
    "page": ("صفحة", "page"),
}


class InvoiceError(Exception):
    """Raised when the invoice file cannot be used."""


def label(key: str, lang: str) -> str:
    """Pick the label for the chosen language. Bilingual invoices use Arabic
    labels because the layout is right-to-left; English text appears under it."""
    ar, en = LABELS[key]
    return en if lang == "en" else ar


def rtl(text: str) -> str:
    """Reshape Arabic letters and apply the bidi algorithm."""
    if not text:
        return ""
    return get_display(arabic_reshaper.reshape(str(text)))


def has_arabic(text: str) -> bool:
    """True when the text contains Arabic letters (digits alone do not count)."""
    return any(("\u0621" <= char <= "\u0652") or ("\u066e" <= char <= "\u06d3") for char in str(text))


def money(value: float, currency: str, lang: str, arabic_digits: bool) -> str:
    symbol = CURRENCY_AR.get(currency.upper(), currency) if lang != "en" else currency
    amount = f"{value:,.2f}"
    if arabic_digits:
        amount = amount.translate(ARABIC_DIGITS)
    return f"{amount} {symbol}".strip()


def fmt_date(value: str, arabic_digits: bool) -> str:
    if not value:
        return "-"
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%Y/%m/%d"):
        try:
            parsed = datetime.strptime(value, fmt).date()
            break
        except ValueError:
            continue
    else:
        parsed = None
    text = parsed.strftime("%d/%m/%Y") if parsed else str(value)
    return text.translate(ARABIC_DIGITS) if arabic_digits else text


def require(mapping: dict, key: str, context: str) -> str:
    value = mapping.get(key)
    if value in (None, ""):
        raise InvoiceError(f"{context}.{key} is required")
    return str(value)


def load_invoice(path: Path) -> dict:
    if not path.exists():
        raise InvoiceError(f"invoice file not found: {path}")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise InvoiceError(f"invalid JSON in {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise InvoiceError("invoice JSON must be an object")

    require(data, "invoice_number", "invoice")
    data.setdefault("currency", "EGP")
    data.setdefault("vat_rate", 0)

    seller = data.get("seller") or {}
    client = data.get("client") or {}
    if not (seller.get("name_ar") or seller.get("name_en")):
        raise InvoiceError("invoice.seller.name_ar or name_en is required")
    if not (client.get("name_ar") or client.get("name_en")):
        raise InvoiceError("invoice.client.name_ar or name_en is required")

    items = data.get("items") or []
    if not items:
        raise InvoiceError("invoice.items must contain at least one line")
    for index, item in enumerate(items, start=1):
        if not (item.get("description_ar") or item.get("description_en")):
            raise InvoiceError(f"invoice.items[{index}] needs description_ar or description_en")
        for field in ("quantity", "unit_price"):
            try:
                item[field] = float(item.get(field, 0))
            except (TypeError, ValueError) as exc:
                raise InvoiceError(f"invoice.items[{index}].{field} must be a number") from exc
        item["discount_pct"] = float(item.get("discount_pct", 0) or 0)
    try:
        data["vat_rate"] = float(data["vat_rate"])
    except (TypeError, ValueError) as exc:
        raise InvoiceError("invoice.vat_rate must be a number") from exc
    return data


def compute_totals(invoice: dict) -> dict:
    lines = []
    subtotal = 0.0
    discount_total = 0.0
    for item in invoice["items"]:
        gross = item["quantity"] * item["unit_price"]
        discount = gross * item["discount_pct"] / 100.0
        net = gross - discount
        subtotal += gross
        discount_total += discount
        lines.append({**item, "gross": round(gross, 2), "discount": round(discount, 2), "net": round(net, 2)})
    taxable = subtotal - discount_total
    vat = taxable * invoice["vat_rate"] / 100.0
    return {
        "lines": lines,
        "subtotal": round(subtotal, 2),
        "discount_total": round(discount_total, 2),
        "taxable": round(taxable, 2),
        "vat": round(vat, 2),
        "total": round(taxable + vat, 2),
    }


def wrap(text: str, font: str, size: float, max_width: float) -> list[str]:
    """Wrap text into lines that fit max_width for the given font."""
    words = str(text).split()
    if not words:
        return [""]
    lines, current = [], words[0]
    for word in words[1:]:
        candidate = f"{current} {word}"
        if pdfmetrics.stringWidth(candidate, font, size) <= max_width:
            current = candidate
        else:
            lines.append(current)
            current = word
    lines.append(current)
    return lines


def text_at(c: canvas.Canvas, x: float, y: float, text: str, font: str, size: float,
            color, align: str = "right", width: float = 0.0) -> None:
    c.setFont(font, size)
    c.setFillColor(color)
    if align == "right":
        c.drawRightString(x + width, y, text)
    elif align == "center":
        c.drawCentredString(x + width / 2.0, y, text)
    else:
        c.drawString(x, y, text)


class InvoicePDF:
    def __init__(self, invoice: dict, totals: dict, lang: str, arabic_digits: bool):
        self.invoice = invoice
        self.totals = totals
        self.lang = lang
        self.arabic_digits = arabic_digits
        self.rtl = lang in ("ar", "both")
        self.currency = invoice["currency"]
        self.page = 0
        self.c = None

    # ---------- helpers ----------
    def t(self, key: str) -> str:
        raw = label(key, self.lang)
        return rtl(raw) if self.rtl else raw

    def pick(self, mapping: dict, base: str) -> str:
        """Return the Arabic or English variant of a field for the chosen language."""
        ar = mapping.get(f"{base}_ar")
        en = mapping.get(f"{base}_en")
        if self.lang == "en":
            return en or ar or ""
        if self.lang == "ar":
            return ar or en or ""
        return ar or en or ""

    def local(self, text: str) -> str:
        """Shape a value for drawing, honouring layout direction and digits.

        Digits are converted after shaping: bidi would otherwise reorder a run
        of Arabic-Indic digits and reverse the number.
        """
        text = str(text)
        shaped = rtl(text) if has_arabic(text) and self.rtl else text
        return shaped.translate(ARABIC_DIGITS) if self.arabic_digits else shaped

    def money(self, value: float) -> str:
        return self.local(money(value, self.currency, self.lang, False))

    # ---------- page scaffolding ----------
    def new_page(self) -> None:
        if self.c is not None:
            self.c.showPage()
        self.page += 1
        self.draw_footer()
        self.y = PAGE_H - MARGIN

    def draw_footer(self) -> None:
        c = self.c
        c.setStrokeColor(LINE)
        c.setLineWidth(0.6)
        c.line(MARGIN, 52, PAGE_W - MARGIN, 52)
        c.setFont(FONT_REG, 8)
        c.setFillColor(GREY)
        ref = f"{self.invoice['invoice_number']}"
        c.drawString(MARGIN, 40, f"Invoice {ref}")
        page_label = label("page", self.lang)
        page_text = f"{page_label} {self.page}" if self.lang == "en" else f"{rtl(page_label)} {self.page}"
        c.drawRightString(PAGE_W - MARGIN, 40, page_text)

    def ensure(self, height: float) -> None:
        if self.y - height < BOTTOM_LIMIT:
            self.new_page()

    # ---------- sections ----------
    def draw_header(self) -> None:
        c = self.c
        band = 100
        c.setFillColor(NAVY)
        c.rect(0, PAGE_H - band, PAGE_W, band, stroke=0, fill=1)
        c.setFillColor(ACCENT)
        c.rect(0, PAGE_H - band - 4, PAGE_W, 4, stroke=0, fill=1)

        seller = self.invoice["seller"]
        text_at(c, MARGIN, PAGE_H - 50, self.local(self.pick(seller, "name")), FONT_BOLD, 20, WHITE, "right", CONTENT_W)
        tagline = self.pick(seller, "tagline")
        if tagline:
            text_at(c, MARGIN, PAGE_H - 68, self.local(tagline), FONT_REG, 9.5,
                    colors.HexColor("#C9D6E2"), "right", CONTENT_W)

        c.setFillColor(WHITE)
        if self.lang == "en":
            c.setFont(FONT_BOLD, 18)
            c.drawString(MARGIN, PAGE_H - 50, "INVOICE")
        else:
            c.setFont(FONT_BOLD, 18)
            c.drawString(MARGIN, PAGE_H - 50, rtl(LABELS["invoice"][0]))
            c.setFont(FONT_REG, 9)
            c.setFillColor(colors.HexColor("#C9D6E2"))
            c.drawString(MARGIN, PAGE_H - 66, "INVOICE")
        self.y = PAGE_H - band - 26

    def pair(self, y: float, label_text: str, value_text: str, anchor: float, size: float = 9,
             color=GREY, value_color=NAVY, align: str = "left") -> None:
        """Draw a label/value pair without letting bidi reverse the value."""
        c = self.c
        value = self.local(value_text)
        if not self.rtl:
            c.setFont(FONT_REG, size)
            c.setFillColor(color)
            text = f"{label_text}: {value}"
            if align == "right":
                c.drawRightString(anchor, y, text)
            else:
                c.drawString(anchor, y, text)
            return
        shown = rtl(label_text)
        c.setFont(FONT_REG, size)
        c.setFillColor(color)
        c.drawRightString(anchor, y, shown)
        width = pdfmetrics.stringWidth(shown, FONT_REG, size)
        c.setFillColor(value_color)
        c.drawRightString(anchor - width - 5, y, value)

    def draw_meta(self) -> None:
        c = self.c
        seller = self.invoice["seller"]
        rows = [
            (label("invoice_no", self.lang), str(self.invoice["invoice_number"])),
            (label("issue_date", self.lang), fmt_date(self.invoice.get("issue_date"), self.arabic_digits)),
            (label("due_date", self.lang), fmt_date(self.invoice.get("due_date"), self.arabic_digits)),
        ]
        top = self.y
        for key, value in rows:
            shown_key = rtl(key) if has_arabic(key) and self.rtl else key
            c.setFont(FONT_REG, 9)
            c.setFillColor(GREY)
            c.drawString(MARGIN, top, shown_key)
            offset = pdfmetrics.stringWidth(shown_key, FONT_REG, 9) + 10
            c.setFont(FONT_BOLD, 10)
            c.setFillColor(NAVY)
            c.drawString(MARGIN + offset, top, self.local(value))
            top -= 16

        y = self.y
        address = self.pick(seller, "address")
        if address:
            text_at(c, MARGIN, y, self.local(address), FONT_REG, 9, GREY, "right", CONTENT_W)
            y -= 13
        for key, value in (("tax_id", seller.get("tax_id")), ("phone", seller.get("phone")), ("email", seller.get("email"))):
            if value:
                self.pair(y, label(key, self.lang), str(value), PAGE_W - MARGIN, align="right")
                y -= 13

        self.y = min(y, top) - 4
        c.setStrokeColor(LINE)
        c.setLineWidth(0.7)
        c.line(MARGIN, self.y, PAGE_W - MARGIN, self.y)
        self.y -= 16

    def draw_client(self) -> None:
        c = self.c
        client = self.invoice["client"]
        address = self.pick(client, "address")
        extras = [("tax_id", client.get("tax_id")), ("email", client.get("email"))]
        extras = [(key, value) for key, value in extras if value]

        height = 30 + 12 * (len(extras) + (1 if address else 0))
        self.ensure(height + 20)
        c.setFillColor(LIGHT)
        c.rect(MARGIN, self.y - height, CONTENT_W, height, stroke=0, fill=1)

        anchor = PAGE_W - MARGIN - 10 if self.rtl else MARGIN + 10
        heading = label("bill_to", self.lang)
        c.setFont(FONT_REG, 8)
        c.setFillColor(GREY)
        if self.rtl:
            c.drawRightString(anchor, self.y - 12, rtl(heading))
        else:
            c.drawString(anchor, self.y - 12, heading)
        c.setFont(FONT_BOLD, 12)
        c.setFillColor(NAVY)
        if self.rtl:
            c.drawRightString(anchor, self.y - 27, self.local(self.pick(client, "name")))
        else:
            c.drawString(anchor, self.y - 27, self.local(self.pick(client, "name")))

        y = self.y - 40
        if address:
            c.setFont(FONT_REG, 9)
            c.setFillColor(GREY)
            if self.rtl:
                c.drawRightString(anchor, y, self.local(address))
            else:
                c.drawString(anchor, y, self.local(address))
            y -= 12
        for key, value in extras:
            self.pair(y, label(key, self.lang), str(value), anchor)
            y -= 12
        self.y -= height + 16

    def columns(self):
        if self.rtl:
            return [
                ("desc", 310, 245, "right"),
                ("qty", 265, 45, "center"),
                ("price", 180, 85, "right"),
                ("disc", 125, 55, "right"),
                ("line_total", 40, 85, "right"),
            ]
        return [
            ("desc", 40, 245, "left"),
            ("qty", 285, 45, "center"),
            ("price", 330, 85, "right"),
            ("disc", 415, 55, "right"),
            ("line_total", 470, 85, "right"),
        ]

    def draw_table_header(self) -> None:
        c = self.c
        height = 30 if self.lang == "both" else 24
        c.setFillColor(NAVY)
        c.rect(MARGIN, self.y - height, CONTENT_W, height, stroke=0, fill=1)
        for key, x, width, align in self.columns():
            if self.lang == "en":
                text_at(c, x + 4, self.y - 15, LABELS[key][1], FONT_BOLD, 8.5, WHITE, align, width - 8)
            else:
                text_at(c, x + 4, self.y - 14, rtl(LABELS[key][0]), FONT_BOLD, 8.5, WHITE, align, width - 8)
                if self.lang == "both":
                    text_at(c, x + 4, self.y - 24, LABELS[key][1], FONT_REG, 6.8,
                            colors.HexColor("#C9D6E2"), align, width - 8)
        self.y -= height

    def draw_rows(self) -> None:
        c = self.c
        columns = self.columns()
        for index, line in enumerate(self.totals["lines"], start=1):
            desc_ar = line.get("description_ar") or ""
            desc_en = line.get("description_en") or ""
            if self.lang == "en":
                desc_lines = wrap(desc_en or desc_ar, FONT_REG, 9, 235)
            elif self.lang == "ar":
                desc_lines = wrap(rtl(desc_ar or desc_en), FONT_REG, 9.5, 235)
            else:
                desc_lines = wrap(rtl(desc_ar or desc_en), FONT_REG, 9.5, 235)
                if desc_en:
                    desc_lines += wrap(desc_en, FONT_REG, 8, 235)

            row_height = max(28, 14 + 11.5 * len(desc_lines))
            self.ensure(row_height + 4)
            if self.y == PAGE_H - MARGIN:
                self.draw_table_header()

            c.setStrokeColor(LINE)
            c.setLineWidth(0.5)
            c.line(MARGIN, self.y - row_height, PAGE_W - MARGIN, self.y - row_height)

            for key, x, width, align in columns:
                if key == "desc":
                    ty = self.y - 13
                    for text_line in desc_lines:
                        text_at(c, x + 4, ty, text_line, FONT_REG, 9.5 if text_line is desc_lines[0] else 8.5,
                                NAVY, align, width - 8)
                        ty -= 11.5
                elif key == "qty":
                    value = f"{line['quantity']:g}"
                    text_at(c, x, self.y - 17, self.local(value), FONT_REG, 9, NAVY, align, width)
                elif key == "price":
                    text_at(c, x, self.y - 17, self.money(line["unit_price"]), FONT_REG, 9, NAVY, align, width)
                elif key == "disc":
                    value = f"{line['discount_pct']:g}%"
                    text_at(c, x, self.y - 17, self.local(value), FONT_REG, 9, GREY, align, width)
                else:
                    text_at(c, x, self.y - 17, self.money(line["net"]), FONT_BOLD, 9, NAVY, align, width)
            self.y -= row_height

    def draw_totals(self) -> None:
        c = self.c
        rate = self.invoice["vat_rate"]
        rate_text = f"{rate:g}%"
        rows = [(label("subtotal", self.lang), self.money(self.totals["subtotal"]), None)]
        if self.totals["discount_total"]:
            rows.append((label("discount", self.lang), "- " + self.money(self.totals["discount_total"]), None))
        rows.append((label("vat", self.lang), self.money(self.totals["vat"]), rate_text if rate else None))

        height = 18 * len(rows) + 44
        self.ensure(height + 12)
        box_w = 250
        x = PAGE_W - MARGIN - box_w if self.rtl else MARGIN
        value_right = x + 120
        label_right = x + box_w
        y = self.y - 8
        for key_label, value, suffix in rows:
            c.setFillColor(GREY)
            c.setFont(FONT_REG, 9.5)
            if self.rtl:
                shown = rtl(key_label)
                if suffix:
                    shown = f"{self.local(suffix)} {shown}"
                c.drawRightString(label_right, y, shown)
                c.setFillColor(NAVY)
                c.drawRightString(value_right, y, value)
            else:
                text = key_label if not suffix else f"{key_label} ({suffix})"
                c.drawString(x, y, text)
                c.setFillColor(NAVY)
                c.drawRightString(label_right, y, value)
            y -= 18

        c.setFillColor(ACCENT)
        c.rect(x, y - 26, box_w, 30, stroke=0, fill=1)
        c.setFont(FONT_BOLD, 10)
        c.setFillColor(WHITE)
        total_label = label("total", self.lang)
        if self.rtl:
            c.drawRightString(label_right - 10, y - 14, rtl(total_label))
            c.setFont(FONT_BOLD, 13)
            c.drawRightString(value_right, y - 16, self.money(self.totals["total"]))
        else:
            c.drawString(x + 10, y - 14, total_label)
            c.setFont(FONT_BOLD, 13)
            c.drawRightString(label_right - 10, y - 16, self.money(self.totals["total"]))
        self.y = y - 40

    def draw_blocks(self) -> None:
        c = self.c
        blocks = []
        for key, field in (("notes", "notes"), ("terms", "payment_terms")):
            text_value = self.pick(self.invoice, field)
            if text_value:
                blocks.append((key, text_value))

        bank = self.invoice.get("bank") or {}
        bank_lines = [f"{name}: {value}" for name, value in (
            ("Bank", bank.get("bank_name")),
            ("Account", bank.get("account_name")),
            ("IBAN", bank.get("iban")),
            ("SWIFT", bank.get("swift")),
        ) if value]
        if bank_lines:
            blocks.append(("bank", chr(10).join(bank_lines)))

        for key, text_value in blocks:
            lines = []
            for paragraph in str(text_value).splitlines():
                shaped = rtl(paragraph) if has_arabic(paragraph) else paragraph
                lines.extend(wrap(shaped, FONT_REG, 9, CONTENT_W - 20))
            height = 20 + 11.5 * len(lines)
            self.ensure(height + 8)
            heading = label(key, self.lang)
            c.setFont(FONT_BOLD, 8.5)
            c.setFillColor(ACCENT)
            c.drawString(MARGIN, self.y - 10, rtl(heading) if self.rtl else heading)
            y = self.y - 24
            c.setFont(FONT_REG, 9)
            c.setFillColor(GREY)
            for line in lines:
                c.drawString(MARGIN, y, line)
                y -= 11.5
            self.y = y - 4

    # ---------- build ----------
    def build(self, path: Path) -> None:
        self.path = path
        self.c = canvas.Canvas(str(path), pagesize=A4)
        self.page = 1
        self.draw_footer()
        self.y = PAGE_H - MARGIN
        self.draw_header()
        self.draw_meta()
        self.draw_client()
        self.draw_table_header()
        self.draw_rows()
        self.draw_totals()
        self.draw_blocks()
        self.c.save()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate a bilingual Arabic/English PDF invoice.")
    parser.add_argument("--input", required=True, type=Path, help="invoice JSON file")
    parser.add_argument("--out", default=Path("invoice.pdf"), type=Path, help="output PDF path (default invoice.pdf)")
    parser.add_argument("--lang", choices=("ar", "en", "both"), default=None,
                        help="layout language; defaults to the invoice's own language field or 'ar'")
    parser.add_argument("--arabic-digits", action="store_true", help="print numbers with Arabic-Indic digits")
    parser.add_argument("--font-dir", type=Path, default=Path(__file__).resolve().parent / "fonts",
                        help="directory holding Amiri-Regular.ttf and Amiri-Bold.ttf")
    args = parser.parse_args(argv)

    regular = args.font_dir / "Amiri-Regular.ttf"
    bold = args.font_dir / "Amiri-Bold.ttf"
    if not regular.exists() or not bold.exists():
        print(f"error: Amiri font files not found in {args.font_dir}", file=sys.stderr)
        return 2
    pdfmetrics.registerFont(TTFont(FONT_REG, str(regular)))
    pdfmetrics.registerFont(TTFont(FONT_BOLD, str(bold)))

    try:
        invoice = load_invoice(args.input)
    except InvoiceError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    lang = args.lang or invoice.get("language") or "ar"
    if lang not in ("ar", "en", "both"):
        print(f"error: unsupported language {lang!r} in the invoice file", file=sys.stderr)
        return 2

    totals = compute_totals(invoice)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    InvoicePDF(invoice, totals, lang, args.arabic_digits).build(args.out)
    print(f"{args.out} written - {invoice['invoice_number']}, total {totals['total']:,.2f} {invoice['currency']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
