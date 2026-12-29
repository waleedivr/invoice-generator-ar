# Invoice Generator (Arabic / English)

A single-file Python script that turns an invoice JSON file into a clean PDF
with correct Arabic right-to-left typography, VAT, discounts and optional
Arabic-Indic digits.

![Bilingual invoice preview](docs/preview-bilingual.png)

## Why it exists

Most PDF libraries render Arabic as disconnected, left-to-right letters because
they never shape the glyphs or run the Unicode bidi algorithm. This generator
does both before drawing: `arabic-reshaper` joins the letters and `python-bidi`
orders the runs, so the PDF reads correctly in any viewer, with no font
fallback surprises.

## Features

- Arabic, English, or bilingual layout (bilingual uses RTL with English
  subtitles on the table and item descriptions)
- Correct Arabic shaping and bidi ordering, including mixed Arabic/Latin lines
- VAT at any rate, per-line percentage discounts, subtotal and total due
- Optional Arabic-Indic digits (`١٢٣`) for the whole document
- Currency labels for EGP, USD, SAR, AED, EUR, GBP and KWD
- Automatic pagination when the item list runs past one page
- Validation with clear error messages and exit code `2`

## Install

```bash
git clone https://github.com/waleedivr/invoice-generator-ar.git
cd invoice-generator-ar
python3 -m pip install -r requirements.txt
```

Requires Python 3.8+. The Amiri font is bundled in `fonts/`, so nothing else is
needed.

## Use

```bash
# Bilingual (Arabic + English), the layout used in the preview above
python3 invoice_generator.py --input sample_invoice.json --out invoice.pdf

# Arabic only, with Arabic-Indic digits
python3 invoice_generator.py --input sample_invoice.json --out invoice.pdf --lang ar --arabic-digits

# English only
python3 invoice_generator.py --input sample_invoice.json --out invoice.pdf --lang en

# Another font family
python3 invoice_generator.py --input invoice.json --out invoice.pdf --font-dir ./my-fonts
```

`--lang` overrides the `language` field in the JSON. Allowed values: `ar`,
`en`, `both`. Default: the invoice's own `language`, or `ar`.

Generated examples are in [`examples/`](examples/):
[`sample_invoice_ar_en.pdf`](examples/sample_invoice_ar_en.pdf) and
[`sample_invoice_arabic_digits.pdf`](examples/sample_invoice_arabic_digits.pdf).

## Invoice format

```json
{
  "invoice_number": "INV-2026-0142",
  "issue_date": "2026-12-15",
  "due_date": "2027-01-14",
  "currency": "EGP",
  "language": "both",
  "vat_rate": 14,
  "seller": {
    "name_ar": "حلول النيل الرقمية",
    "name_en": "Nile Digital Solutions",
    "tagline_ar": "تحول رقمي وأمن معلومات · القاهرة، مصر",
    "tagline_en": "Digital transformation & information security · Cairo, Egypt",
    "address_ar": "١٢ شارع مصطفى النحاس، مدينة نصر، القاهرة",
    "address_en": "12 Mostafa El-Nahas St., Nasr City, Cairo",
    "tax_id": "512-884-190",
    "phone": "+20 100 001 9101",
    "email": "billing@niledigital.example"
  },
  "client": {
    "name_ar": "مجموعة الدلتا للأغذية",
    "name_en": "Delta Foods Group",
    "address_ar": "طريق الإسماعيلية، الزقازيق، الشرقية",
    "address_en": "Ismailia Road, Zagazig, Sharqia",
    "tax_id": "221-470-663",
    "email": "accounts@deltafoods.example"
  },
  "items": [
    {
      "description_ar": "ترخيص منصة ERP سنوي - ٢٥ مستخدم",
      "description_en": "ERP platform licence, annual - 25 users",
      "quantity": 1,
      "unit_price": 48000
    },
    {
      "description_ar": "تدريب فريق المبيعات - ورشة عمل يومين",
      "description_en": "Sales team training - two-day workshop",
      "quantity": 2,
      "unit_price": 9000,
      "discount_pct": 10
    }
  ],
  "notes_ar": "الأسعار لا تشمل أي خدمات إضافية لم تُذكر في هذه الفاتورة.",
  "notes_en": "Prices exclude any service not listed on this invoice.",
  "payment_terms_ar": "السداد خلال ٣٠ يومًا من تاريخ الإصدار.",
  "payment_terms_en": "Net 30 from the issue date.",
  "bank": {
    "bank_name": "البنك الأهلي المصري / National Bank of Egypt",
    "account_name": "Nile Digital Solutions",
    "iban": "EG380003000012345678901234567",
    "swift": "NBEGEGCX"
  }
}
```

| Field | Required | Notes |
| --- | --- | --- |
| `invoice_number` | yes | printed in the header meta block and the footer |
| `seller.name_ar` / `name_en` | one of them | the other is used as a fallback |
| `client.name_ar` / `name_en` | one of them | |
| `items[]` | yes | at least one line, each needs a description and `quantity` + `unit_price` |
| `vat_rate` | no | percentage, e.g. `14`; default `0` |
| `currency` | no | default `EGP` |
| `language` | no | `ar`, `en` or `both`; default `ar` |
| `issue_date`, `due_date` | no | `YYYY-MM-DD` or `DD/MM/YYYY`, printed as `DD/MM/YYYY` |
| `seller.tax_id`, `phone`, `email`, `address_*`, `tagline_*` | no | printed in the header block |
| `client.tax_id`, `email`, `address_*` | no | printed in the bill-to block |
| `notes_*`, `payment_terms_*` | no | printed above the footer |
| `bank.bank_name`, `account_name`, `iban`, `swift` | no | printed as a bank details block |
| `items[].discount_pct` | no | per-line discount percentage |

Totals are calculated, never taken from the file:

```
line gross   = quantity * unit_price
line net     = gross - gross * discount_pct / 100
subtotal     = sum(line gross)
discount     = sum(line gross - line net)
taxable      = subtotal - discount
VAT          = taxable * vat_rate / 100
total due    = taxable + VAT
```

The bundled sample totals EGP 114,000.00 before a EGP 1,800.00 discount,
EGP 15,708.00 VAT at 14% and EGP 127,908.00 due.

## Arabic-Indic digits

`--arabic-digits` converts digits after the text has been shaped. That order
matters: if the digits are converted first, the bidi algorithm treats them as an
Arabic-number run and reverses the groups, turning `512-884-190` into
`190-884-512`.

## Project structure

```
invoice-generator-ar/
├── invoice_generator.py
├── sample_invoice.json
├── requirements.txt
├── fonts/
│   ├── Amiri-Regular.ttf
│   ├── Amiri-Bold.ttf
│   ├── OFL.txt
│   └── README.md
├── examples/
│   ├── sample_invoice_ar_en.pdf
│   └── sample_invoice_arabic_digits.pdf
├── docs/
│   ├── preview-bilingual.png
│   └── preview-arabic-digits.png
├── tests/
│   └── test_invoice.py
├── LICENSE
└── README.md
```

## Tests

```bash
python3 -m unittest discover -s tests -v
```

The suite checks the totals math, renders the sample in all three languages,
confirms a valid multi-page-capable PDF is written, and covers the validation
errors and the digit-conversion order.

## License

MIT for the code. The bundled Amiri font is under the SIL Open Font License 1.1
(see `fonts/OFL.txt`).
