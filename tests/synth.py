"""Synthetic tax documents for tests. Every document carries FAKE identity data (SSN in the 900-series, which is
never issued) so tests can prove none of it ever leaves the intake tools."""

from __future__ import annotations

from pathlib import Path

from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas

# ---- fake identity data: none of this may appear in any tool output --------------------------------------
IDENTITY = {
    "ssn": "900-12-3456",
    "name": "Jane Q. Testwell",
    "street": "742 Evergreen Terrace",
    "city": "Springfield, UT 84999",
    "ein": "98-7654321",
    "control": "CTRL-445566",
    "employer": "Acme Widgets Inc",
    "account": "4111222233334444",
}
FORBIDDEN = [
    "900-12-3456", "900123456", "900 12 3456", "Testwell", "Jane", "Evergreen", "Springfield", "84999",
    "98-7654321", "987654321", "CTRL-445566", "Acme", "Widgets", "4111222233334444",
]

GOOD = dict(box1="52,310.45", box2="6,120.30", box3="52,310.45", box4="3,243.25", box5="52,310.45", box6="758.50")
GOOD_NUM = {"box1_wages": 52310.45, "box2_federal_withheld": 6120.30, "box3_ss_wages": 52310.45,
            "box4_ss_withheld": 3243.25, "box5_medicare_wages": 52310.45, "box6_medicare_withheld": 758.50}

LABELS = {
    "box1": ("1", "Wages, tips, other compensation"),
    "box2": ("2", "Federal income tax withheld"),
    "box3": ("3", "Social security wages"),
    "box4": ("4", "Social security tax withheld"),
    "box5": ("5", "Medicare wages and tips"),
    "box6": ("6", "Medicare tax withheld"),
}


def _identity_block(c: canvas.Canvas, y0: float = 760, x0: float = 40) -> None:
    c.setFont("Helvetica", 8)
    c.drawString(x0, y0, f"a Employee's social security number  {IDENTITY['ssn']}")
    c.drawString(x0, y0 - 12, f"b Employer identification number (EIN)  {IDENTITY['ein']}")
    c.drawString(x0, y0 - 24, f"c Employer's name, address, and ZIP code  {IDENTITY['employer']}, {IDENTITY['street']}, {IDENTITY['city']}")
    c.drawString(x0, y0 - 36, f"d Control number  {IDENTITY['control']}   Acct {IDENTITY['account']}")
    c.drawString(x0, y0 - 48, f"e Employee's name  {IDENTITY['name']}   f {IDENTITY['street']}, {IDENTITY['city']}")


def _title(c, year: int) -> None:
    c.setFont("Helvetica-Bold", 12)
    c.drawString(40, 800, f"Form W-2 Wage and Tax Statement  {year}")


def _grid_cells(c, v, ox: float, oy: float, scale: float = 1.0) -> None:
    """IRS-style: box number + label in a cell's top-left, amount printed BELOW the label."""
    cells = [("box1", 0, 0), ("box2", 1, 0), ("box3", 0, 1), ("box4", 1, 1), ("box5", 0, 2), ("box6", 1, 2)]
    for key, col, row in cells:
        x, y = ox + col * 260 * scale, oy - row * 44 * scale
        num, label = LABELS[key]
        c.setFont("Helvetica", 6.5 * scale)
        c.drawString(x, y, f"{num} {label}")
        c.setFont("Helvetica", 10 * scale)
        c.drawRightString(x + 200 * scale, y - 14 * scale, v[key])


def l1_irs_grid(path: Path, v=GOOD, year=2026) -> None:
    c = canvas.Canvas(str(path), pagesize=letter)
    _title(c, year)
    _identity_block(c)
    _grid_cells(c, v, 40, 650)
    c.setFont("Helvetica", 6.5)
    c.drawString(40, 500, "16 State wages, tips, etc.")
    c.drawString(40, 486, "UT 52,310.45")
    c.save()


def l2_vendor_rows(path: Path, v=GOOD, year=2026) -> None:
    c = canvas.Canvas(str(path), pagesize=letter)
    _title(c, year)
    _identity_block(c)
    y = 620
    c.setFont("Helvetica", 10)
    for key in ("box1", "box2", "box3", "box4", "box5", "box6"):
        num, label = LABELS[key]
        c.drawString(60, y, f"Box {num} - {label}:")
        c.drawRightString(520, y, f"${v[key]}")
        y -= 22
    c.save()


def l3_table_with_decoys(path: Path, v=GOOD, year=2026) -> None:
    c = canvas.Canvas(str(path), pagesize=letter)
    _title(c, year)
    _identity_block(c)
    c.setFont("Helvetica-Bold", 9)
    c.drawString(60, 640, "Description")
    c.drawString(430, 640, "Amount")
    y = 620
    c.setFont("Helvetica", 9)
    c.drawString(60, y, "8 Allocated tips (decoy)")
    c.drawRightString(500, y, "1,234.00")
    y -= 18
    for key in ("box1", "box2", "box3", "box4", "box5", "box6"):
        num, label = LABELS[key]
        c.drawString(60, y, f"{num}  {label}")
        c.drawRightString(500, y, v[key])
        y -= 18
    for lab, val in (("16 State wages, tips, etc.", "52,310.45"), ("17 State income tax", "2,100.00"),
                     ("18 Local wages, tips, etc.", "0.00")):
        c.drawString(60, y, lab)
        c.drawRightString(500, y, val)
        y -= 18
    c.save()


def l4_four_copies(path: Path, v=GOOD, year=2026, disagree: bool = False) -> None:
    c = canvas.Canvas(str(path), pagesize=letter)
    for i, (ox, oy) in enumerate([(30, 760), (320, 760), (30, 380), (320, 380)]):
        vv = dict(v)
        if disagree and i == 3:
            vv["box2"] = "7,000.00"
        c.setFont("Helvetica-Bold", 7)
        c.drawString(ox, oy + 12, f"Copy {'BC2D'[i]}  Wage and Tax Statement {year}")
        c.setFont("Helvetica", 6)
        c.drawString(ox, oy, f"SSN {IDENTITY['ssn']}  EIN {IDENTITY['ein']}  {IDENTITY['name']}")
        _grid_cells(c, vv, ox, oy - 30, 0.52)
    c.save()


def l5_labels_left_values_far_right(path: Path, v=GOOD, year=2026) -> None:
    c = canvas.Canvas(str(path), pagesize=letter)
    _title(c, year)
    _identity_block(c)
    y = 640
    c.setFont("Helvetica", 9)
    for key in ("box1", "box2", "box3", "box4", "box5", "box6"):
        num, label = LABELS[key]
        c.drawString(50, y, f"{num} {label} ..........")
        c.drawRightString(560, y, v[key])
        y -= 20
    c.save()


def l6_image_only(path: Path, v=GOOD, year=2026) -> None:
    """A scan: no text layer at all."""
    from PIL import Image, ImageDraw

    img = Image.new("RGB", (1200, 800), "white")
    d = ImageDraw.Draw(img)
    d.text((50, 50), f"Wage and Tax Statement {year}  SSN {IDENTITY['ssn']}", fill="black")
    for i, key in enumerate(("box1", "box2")):
        d.text((50, 120 + 60 * i), f"{LABELS[key][0]} {LABELS[key][1]}  {v[key]}", fill="black")
    c = canvas.Canvas(str(path), pagesize=letter)
    tmp = path.with_suffix(".png")
    img.save(tmp)
    c.drawImage(str(tmp), 20, 300, width=560, height=373)
    c.save()
    tmp.unlink()


def l7_wrapped_label(path: Path, v=GOOD, year=2026) -> None:
    """Box 1's label wraps onto two lines with the amount under the second line -> must fail safe."""
    c = canvas.Canvas(str(path), pagesize=letter)
    _title(c, year)
    _identity_block(c)
    c.setFont("Helvetica", 6.5)
    c.drawString(40, 650, "1 Wages, tips, other")
    c.drawString(40, 641, "compensation")
    c.setFont("Helvetica", 10)
    c.drawRightString(240, 628, v["box1"])
    y = 600
    for key in ("box2", "box3", "box4", "box5", "box6"):
        num, label = LABELS[key]
        c.setFont("Helvetica", 9)
        c.drawString(40, y, f"{num} {label}")
        c.drawRightString(400, y, v[key])
        y -= 20
    c.save()


def l8_inconsistent(path: Path, year=2026) -> None:
    v = dict(GOOD, box4="4,243.25")                    # not 6.2% of box 3
    l5_labels_left_values_far_right(path, v, year)


def l9_wrong_year(path: Path) -> None:
    l5_labels_left_values_far_right(path, GOOD, 2025)


def l10_row_layout_stacked(path: Path, v=GOOD, year=2026) -> None:
    """Dense rows where each label sits directly above the next row's value: the 'below' reading would grab the
    wrong number, so only the same-line value is trustworthy."""
    c = canvas.Canvas(str(path), pagesize=letter)
    _title(c, year)
    _identity_block(c)
    y = 640
    for key in ("box1", "box2", "box3", "box4", "box5", "box6"):
        num, label = LABELS[key]
        c.setFont("Helvetica", 9)
        c.drawString(50, y, f"{num} {label}")
        c.drawRightString(460, y, v[key])
        y -= 11
    c.save()


# ---- 1099s ---------------------------------------------------------------------------------------------------
def f1099_int(path: Path, year=2026) -> None:
    c = canvas.Canvas(str(path), pagesize=letter)
    c.setFont("Helvetica-Bold", 12)
    c.drawString(40, 800, f"Form 1099-INT Interest Income {year}")
    _identity_block(c)
    c.setFont("Helvetica", 9)
    rows = [("1 Interest income", "1,250.75"), ("3 Interest on U.S. Savings Bonds and Treasury obligations", "300.00"),
            ("4 Federal income tax withheld", "0.00"), ("8 Tax-exempt interest", "45.10")]
    y = 640
    for lab, val in rows:
        c.drawString(50, y, lab)
        c.drawRightString(560, y, val)
        y -= 20
    c.save()


def f1099_div(path: Path, year=2026) -> None:
    c = canvas.Canvas(str(path), pagesize=letter)
    c.setFont("Helvetica-Bold", 12)
    c.drawString(40, 800, f"Form 1099-DIV Dividends and Distributions {year}")
    _identity_block(c)
    c.setFont("Helvetica", 9)
    rows = [("1a Total ordinary dividends (includes qualified dividends)", "2,000.00"),
            ("1b Qualified dividends", "1,500.00"), ("2a Total capital gain distr.", "400.00"),
            ("4 Federal income tax withheld", "0.00"), ("5 Section 199A dividends", "120.00")]
    y = 640
    for lab, val in rows:
        c.drawString(50, y, lab)
        c.drawRightString(560, y, val)
        y -= 20
    c.save()


def f1099_nec(path: Path, year=2026) -> None:
    c = canvas.Canvas(str(path), pagesize=letter)
    c.setFont("Helvetica-Bold", 12)
    c.drawString(40, 800, f"Form 1099-NEC Nonemployee Compensation {year}")
    _identity_block(c)
    c.setFont("Helvetica", 9)
    y = 640
    for lab, val in (("1 Nonemployee compensation", "18,500.00"), ("4 Federal income tax withheld", "0.00")):
        c.drawString(50, y, lab)
        c.drawRightString(560, y, val)
        y -= 20
    c.save()


def composite_int_div(path: Path, year=2026) -> None:
    c = canvas.Canvas(str(path), pagesize=letter)
    c.drawString(40, 800, f"Consolidated 1099 Tax Information {year}: Form 1099-INT and Form 1099-DIV")
    c.drawString(50, 700, "1 Interest income   10.00")
    c.save()


WORKING_W2_LAYOUTS = {
    "irs_grid": l1_irs_grid, "vendor_rows": l2_vendor_rows, "table_with_decoys": l3_table_with_decoys,
    "four_copies": l4_four_copies, "labels_left_values_right": l5_labels_left_values_far_right,
    "dense_rows": l10_row_layout_stacked,
}
FAIL_SAFE_W2_LAYOUTS = {
    "copies_disagree": lambda p: l4_four_copies(p, disagree=True),
    "image_only_scan": l6_image_only,
    "wrapped_label": l7_wrapped_label,
    "inconsistent_values": l8_inconsistent,
    "wrong_year": l9_wrong_year,
}
