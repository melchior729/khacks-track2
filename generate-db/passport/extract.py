"""Readers for the source formats (PDF tables, xlsx rows, .eml) and value parsers."""
from __future__ import annotations

import datetime as dt
import email
import email.policy
import re
import unicodedata
from pathlib import Path

import openpyxl
import pymupdf
from openpyxl.utils import get_column_letter


def norm(s) -> str:
    """Collapse whitespace (PDF cells wrap onto several lines)."""
    return re.sub(r"\s+", " ", str(s)).strip() if s is not None else ""


def key(s) -> str:
    """Accent- and case-insensitive label key: 'Numéro de\\nfacture' -> 'numero de facture'."""
    s = unicodedata.normalize("NFKD", norm(s).replace("’", "'"))
    return "".join(c for c in s if not unicodedata.combining(c)).lower()


# --- PDF -------------------------------------------------------------------------------

class PdfPage:
    def __init__(self, path: Path, page_no: int = 1):
        with pymupdf.open(path) as doc:
            page = doc[page_no - 1]
            self.text: str = str(page.get_text())
            self.tables: list[list[list]] = [t.extract() for t in page.find_tables().tables]  # type: ignore[union-attr]
        self.page_no = page_no

    @property
    def flat_text(self) -> str:
        return norm(self.text)

    def fields(self) -> dict[str, str]:
        """Label/value pairs from header tables laid out as [label, value, label, value]."""
        out = {}
        for table in self.tables:
            for row in table:
                for i in range(0, len(row) - 1, 2):
                    if row[i] and row[i + 1]:
                        out.setdefault(key(row[i]), norm(row[i + 1]))
        return out

    def table(self, first_header: str) -> list[dict[str, str]]:
        """Rows of the table whose first header cell matches, as {header_key: cell}."""
        for table in self.tables:
            if table and key(table[0][0]) == key(first_header):
                headers = [key(h) for h in table[0]]
                return [dict(zip(headers, row)) for row in table[1:]]
        return []

    def issuer(self) -> str:
        """First line that is not the event footer or page number: the letterhead name."""
        for line in self.text.splitlines():
            line = line.strip()
            if line and not re.match(r"(Fictitious|Entreprise fictive|Page \d)", line):
                return line
        return ""


# --- xlsx --------------------------------------------------------------------------------

def xlsx_rows(path: Path, sheet: str):
    """Yield (row_number, values, locator) for every row; locator spans the used columns."""
    wb = openpyxl.load_workbook(path, data_only=True, read_only=True)
    ws = wb[sheet]
    last_col = get_column_letter(ws.max_column)
    for r, values in enumerate(ws.iter_rows(values_only=True), start=1):
        yield r, list(values), f"{sheet}!A{r}:{last_col}{r}"
    wb.close()


def row_locator(sheet: str, r: int, first: str, last: str) -> str:
    return f"{sheet}!{first}{r}:{last}{r}"


# --- email -------------------------------------------------------------------------------

def eml(path: Path) -> tuple[dict, str]:
    with open(path, "rb") as f:
        msg = email.message_from_binary_file(f, policy=email.policy.default)
    part = msg.get_body(preferencelist=("plain", "html"))
    headers = {k.lower(): str(v) for k, v in msg.items()}
    return headers, part.get_content() if part else ""


# --- value parsers -----------------------------------------------------------------------

def is_missing(v) -> bool:
    return v is None or norm(v) == "" or re.fullmatch(r"\[?\s*(TBD|TBC|pending|n/?a)\s*\]?", norm(v), re.I) is not None


def number(v) -> float | None:
    """'2,1' -> 2.1, '1 380,00' -> 1380.0, '1.42 kg' -> 1.42."""
    if isinstance(v, (int, float)):
        return float(v)
    m = re.search(r"-?\d[\d\s ]*(?:[.,]\d+)?", norm(v))
    if not m:
        return None
    return float(re.sub(r"[\s ]", "", m.group()).replace(",", "."))


def fraction(v) -> float | None:
    """'30 %' -> 0.30, 0.3 -> 0.30 (workbooks already store fractions)."""
    if isinstance(v, (int, float)):
        return float(v) if v <= 1 else float(v) / 100
    n = number(v)
    if n is None:
        return None
    return n / 100 if "%" in str(v) or n > 1 else n


def iso_date(v) -> str | None:
    if v is None or v == "":
        return None
    if isinstance(v, dt.datetime):
        return v.date().isoformat()
    if isinstance(v, dt.date):
        return v.isoformat()
    s = norm(v)
    if m := re.fullmatch(r"(\d{1,2})\.(\d{1,2})\.(\d{4})", s):  # 18.09.2026 (German PO)
        return f"{m[3]}-{int(m[2]):02d}-{int(m[1]):02d}"
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", s):
        return s
    return s


def format_value(value_num, value_text, unit) -> str:
    if value_num is None:
        return value_text or "unknown"
    if unit == "fraction":
        return f"{value_num * 100:.1f}".rstrip("0").rstrip(".") + "%"
    return f"{value_num:g} {unit}".strip() if unit else f"{value_num:g}"


COUNTRIES_FR = {
    "emirats arabes unis": "United Arab Emirates",
    "canada": "Canada",
    "etats-unis": "United States",
    "mexique": "Mexico",
    "chine": "China",
    "inde": "India",
}


def country_en(fr_name: str) -> str:
    return COUNTRIES_FR.get(key(fr_name), norm(fr_name))
