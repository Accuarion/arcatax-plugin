"""Business filing guide (Form 1120-S, and the parts Form 1065 shares): line-by-line values to copy onto the paper forms, or, when e-filing is
required, a summary for the e-file provider or preparer. ArcaTax never files.

Built only from ``compute_1120s`` output, the stored inputs and the rules file. Output holds amounts, nicknames and
fixed form labels; the privacy scrubber runs over it as a backstop.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from ..core.privacy import deep_scrub
from .efile_screen import reason
from .schema import BusinessReturnState

PAGE1_LABELS = {
    "1a": "Gross receipts or sales", "1b": "Returns and allowances", "1c": "Balance",
    "2": "Cost of goods sold (Form 1125-A)", "3": "Gross profit", "4": "Net gain (loss) from Form 4797",
    "5": "Other income (loss)", "6": "Total income (loss)", "7": "Compensation of officers",
    "8": "Salaries and wages", "9": "Repairs and maintenance", "10": "Bad debts", "11": "Rents",
    "12": "Taxes and licenses", "13": "Interest", "14": "Depreciation (your Form 4562 figure)", "15": "Depletion",
    "16": "Advertising", "17": "Pension, profit-sharing, etc., plans", "18": "Employee benefit programs",
    "19": "Energy efficient commercial buildings deduction", "20": "Other deductions (attach statement)",
    "21": "Total deductions", "22": "Ordinary business income (loss)", "23a": "Excess net passive income or LIFO tax",
    "23b": "Tax from Schedule D", "23c": "Total tax", "24a": "Estimated tax payments", "24b": "Tax deposited with Form 7004",
    "24c": "Credit for federal tax paid on fuels", "24d": "Elective payment election amount", "24z": "Total payments",
    "25": "Estimated tax penalty", "26": "Amount owed", "27": "Overpayment",
}
K_LABELS = {
    "1": "Ordinary business income (loss)", "2": "Net rental real estate income (loss)", "3a": "Other gross rental income",
    "3b": "Expenses from other rental activities", "3c": "Other net rental income (loss)", "4": "Interest income",
    "5a": "Ordinary dividends", "5b": "Qualified dividends", "6": "Royalties", "7": "Net short-term capital gain (loss)",
    "8a": "Net long-term capital gain (loss)", "9": "Net section 1231 gain (loss)", "10": "Other income (loss)",
    "11": "Section 179 deduction", "12a": "Cash charitable contributions", "12b": "Noncash charitable contributions",
    "12c": "Investment interest expense", "12d": "Section 59(e)(2) expenditures", "12e": "Other deductions",
    "16a": "Tax-exempt interest income", "16b": "Other tax-exempt income", "16c": "Nondeductible expenses",
    "16d": "Distributions", "16f": "Foreign taxes paid or accrued", "17a": "Investment income",
    "18": "Income (loss) reconciliation",
}
K1_BOXES = (("1", "Ordinary business income (loss)"), ("2", "Net rental real estate income (loss)"),
            ("3", "Other net rental income (loss)"), ("4", "Interest income"), ("5a", "Ordinary dividends"),
            ("5b", "Qualified dividends"), ("6", "Royalties"), ("7", "Net short-term capital gain (loss)"),
            ("8a", "Net long-term capital gain (loss)"), ("11", "Section 179 deduction"), ("16C", "Box 16 code C, nondeductible expenses"),
            ("16D", "Box 16 code D, distributions"), ("17A", "Box 17 code A, investment income"))
L_LINES = (("1", "Cash"), ("2a", "Trade notes and accounts receivable"), ("2b", "Less allowance for bad debts"),
           ("3", "Inventories"), ("4", "U.S. government obligations"), ("5", "Tax-exempt securities"),
           ("6", "Other current assets"), ("7", "Loans to shareholders"), ("8", "Mortgage and real estate loans"),
           ("9", "Other investments"), ("10a", "Buildings and other depreciable assets"),
           ("10b", "Less accumulated depreciation"), ("11a", "Depletable assets"), ("11b", "Less accumulated depletion"),
           ("12", "Land"), ("13a", "Intangible assets"), ("13b", "Less accumulated amortization"),
           ("14", "Other assets"), ("15", "Total assets"), ("16", "Accounts payable"),
           ("17", "Mortgages, notes, bonds payable in less than 1 year"), ("18", "Other current liabilities"),
           ("19", "Loans from shareholders"), ("20", "Mortgages, notes, bonds payable in 1 year or more"),
           ("21", "Other liabilities"), ("22", "Capital stock"), ("23", "Additional paid-in capital"),
           ("24", "Retained earnings"), ("25", "Adjustments to shareholders' equity"),
           ("26", "Less cost of treasury stock"), ("27", "Total liabilities and shareholders' equity"))
M1_LINES = (("1", "Net income (loss) per books"), ("2", "Income on Schedule K not recorded on books"),
            ("3a", "Expenses on books not on Schedule K: depreciation"), ("3b", "Travel and entertainment"),
            ("4", "Add lines 1 through 3"), ("5a", "Tax-exempt interest"),
            ("6a", "Deductions on Schedule K not charged against book income: depreciation"),
            ("7", "Add lines 5 and 6"), ("8", "Income (loss) (Schedule K, line 18)"))
M2_LINES = (("1", "Balance at beginning of tax year"), ("2", "Ordinary income from page 1, line 22"),
            ("3", "Other additions"), ("4", "Loss from page 1, line 22"), ("5", "Other reductions"),
            ("6", "Combine lines 1 through 5"), ("7", "Distributions"), ("8", "Balance at end of tax year"))


def _n(x: Any) -> Any:
    if isinstance(x, Decimal):
        return int(x) if x == x.to_integral_value() else str(x)
    return x


def _e(where: str, value: Any, note: str = "") -> dict[str, Any]:
    out = {"where": where, "enter": _n(value)}
    if note:
        out["note"] = note
    return out


def related_forms(result: dict[str, Any], add: Any) -> None:
    """Forms 1125-A, 8949 and 8825 and Schedule D, the same for both kinds of return."""
    fa = result.get("form_1125a")
    if fa:
        L = fa["lines"]
        labels = {"1": "Inventory at beginning of year", "2": "Purchases", "3": "Cost of labor",
                  "4": "Additional section 263A costs", "5": "Other costs (attach statement)",
                  "6": "Total", "7": "Inventory at end of year", "8": "Cost of goods sold (to page 1, line 2)"}
        method_box = {"cost": "9a(i) Cost", "lower_of_cost_or_market": "9a(ii) Lower of cost or market"}
        entries = [_e(f"Line {n}, {labels[n]}", L[n]) for n in labels]
        entries += [_e("Line 9a, method used for valuing closing inventory", "check " + method_box[fa["line_9"]["9a"]]),
                    _e("Line 9b, writedown of subnormal goods", "leave unchecked"),
                    _e("Line 9c, LIFO adopted this year", "leave unchecked"),
                    _e("Line 9e, section 263A applies", "No"),
                    _e("Line 9f, change between opening and closing inventory", "No")]
        add("Form 1125-A, Cost of Goods Sold (Rev. November 2024)", entries, fa["note"])
        if fa["line_5_statement"]:
            add("Form 1125-A line 5 statement (other costs)",
                [_e(r["label"], r["amount"]) for r in fa["line_5_statement"]])
        if fa["closing_items"]:
            add("Closing inventory, item by item (your own count)",
                [_e(r["label"], r["value"], f"cost {_n(r['cost'])}; market {_n(r['market'])}")
                 for r in fa["closing_items"]])

    sd = result.get("schedule_d")
    if sd:
        entries = []
        for line in ("1a", "1b", "2", "3", "8a", "8b", "9", "10"):
            ln = sd["lines"][line]
            if any(ln.values()):
                entries.append(_e(f"Line {line}", f"(d) {_n(ln['d'])}; (e) {_n(ln['e'])}; (g) {_n(ln['g'])}; "
                                                  f"(h) {_n(ln['h'])}"))
        dist = "14" if result["form"] == "1065" else "13"
        entries += [_e("Line 7, net short-term capital gain (loss)", sd["7"]),
                    _e(f"Line {dist}, capital gain distributions", sd[dist]),
                    _e("Line 15, net long-term capital gain (loss)", sd["15"])]
        if "part_iii_23" in sd:
            entries.append(_e("Part III, built-in gains tax (line 23)", sd["part_iii_23"]))
        add(f"Schedule D (Form {result['form']})", entries)
        for box, data in sd.get("form_8949", {}).items():
            rows = [_e(f"{r['description']} ({r['date_acquired']} to {r['date_sold']})",
                       f"(d) {_n(r['d'])}; (e) {_n(r['e'])}; (f) {r['f'] or ''}; (g) {_n(r['g'])}; (h) {_n(r['h'])}")
                    for r in data["rows"]]
            t = data["totals"]
            rows.append(_e("Line 2 totals", f"(d) {_n(t['d'])}; (e) {_n(t['e'])}; (g) {_n(t['g'])}; (h) {_n(t['h'])}"))
            add(f"Form 8949, {'Part I' if box in 'ABC' else 'Part II'}, Box {box}", rows)

    f8825 = result.get("form_8825")
    if f8825:
        for prop in f8825["properties"]:
            add(f"Form 8825, property {prop['property']} ('{prop['nickname']}')",
                [_e("Line 1(b), type code", prop["type_code"]), _e("Line 1(d), fair rental days",
                                                                     prop["fair_rental_days"]),
                 *[_e(f"Line {n}", v) for n, v in prop["lines"].items() if v]],
                prop["address"])
        add("Form 8825, totals", [_e("Line 20a", f8825["20a"]), _e("Line 20b", f8825["20b"]),
                                  _e("Line 23, to Schedule K line 2", f8825["23"])])


def filing_block(s: BusinessReturnState, rules: dict[str, Any], title: str) -> tuple[dict[str, Any], str]:
    """How to file, and the guide's title. Needs the e-file screen result."""
    g, screen = rules["filing_guide"], s.efile_screen
    assert screen is not None
    if screen.efile_required:
        return {"status": "efile_required",
                "how_to_file": f"This return must be filed electronically. {reason(screen, rules)}. Paper is "
                               "not permitted unless the IRS grants a hardship waiver for this tax year or the "
                               "religious exemption applies. Give this summary to an authorized IRS e-file "
                               "provider or a preparer. ArcaTax does not e-file.",
                "waiver": rules["hardship_waiver"]
                }, f"Summary for your e-file provider or preparer (Form {rules['metadata']['form']})"
    meta = rules["metadata"]
    if meta["instructions_year"] != s.tax_year:
        address = (f"Not shown: the mailing addresses ArcaTax has are from the {meta['instructions_year']} "
                   f"instructions, and the {s.tax_year} instructions are not published yet. Check "
                   f"{g['forms_url']} for the {s.tax_year} 'Where To File' table before mailing.")
    else:   # pragma: no cover - activates when the 2026 instructions are added to the rules file
        address = _address(rules, s)
    return {"status": "paper_permitted", "mailing_address": address, "due_date": rules["due_date"]["rule"],
            "extension": g["extension"], "you_write": g["you_write"], "k1_copies": g["k1_copies"]}, title


def build_guide(s: BusinessReturnState, result: dict[str, Any], rules: dict[str, Any]) -> dict[str, Any]:
    g = rules["filing_guide"]
    screen = s.efile_screen
    header = {
        "title": f"Form 1120-S filing guide, tax year {s.tax_year}, for '{s.profile.nickname}'",
        "line_numbers_note": g["line_numbers_note"],
        "arcatax_does_not_file": "ArcaTax does not file returns, on paper or electronically. It computed these "
                                 "figures on your computer; a tax professional should review them before filing.",
    }
    if screen is None:
        return {**header, "status": "efile_screen_needed",
                "message": "Run the e-file mandate screen first (screen_efile_mandate). It decides whether this "
                           "return may be filed on paper at all, so the guide waits for it."}
    sections: list[dict[str, Any]] = []

    def add(title: str, entries: list[dict[str, Any]], note: str = "") -> None:
        sections.append({"title": title, "entries": entries, **({"note": note} if note else {})})

    p1 = result["page1"]
    p1_entries = [_e("Item F, total assets", s.profile.total_assets_end_of_year),
                  _e("Item I, number of shareholders during the year", result["shareholders_during_year"])]
    for line, label in PAGE1_LABELS.items():
        v = p1[line]
        if v or line in ("1a", "1c", "3", "6", "21", "22", "23c", "24z"):
            note = ""
            if line in ("2", "3") and not result.get("page1_lines_2_3_final", False):
                note = "NOT FINAL: the inventory question is unanswered; cost of goods sold (Form 1125-A) is not computed."
            p1_entries.append(_e(f"Line {line}, {label}", v, note))
    if not result.get("page1_lines_2_3_final", False) and not any(e["where"].startswith("Line 2,") for e in p1_entries):
        p1_entries.insert(2, _e("Line 2, Cost of goods sold (Form 1125-A)", p1["2"],
                                "NOT FINAL: the inventory question is unanswered; Form 1125-A is not computed."))
    add("Form 1120-S, page 1", p1_entries)
    if result["line20_statement"]:
        add("Line 20 statement (other deductions)",
            [_e(r["description"], r["deducted"], f"entered {_n(r['entered'])}" if r["entered"] != r["deducted"]
                else "") for r in result["line20_statement"]])

    b = result["schedule_b"]
    inputs = s.inputs_1120s
    add("Schedule B", [
        _e("Question 1, accounting method", s.profile.accounting_method.value if s.profile.accounting_method else
           "answer from your books"),
        _e("Question 11, total receipts (for the $250,000 test)", b["q11_total_receipts"]),
        _e("Question 11, total assets at year end", b["q11_total_assets"]),
        _e("Question 11 answer", {True: "Yes", False: "No", None: "unknown (enter total assets)"}[b["q11_answer_yes"]],
           "Yes means Schedules L and M-1 are not required."),
        _e("Questions 3, 4a, 4b, 5a, 5b, 6, 8, 9, 10, 12, 13, 15", "No / 0",
           "ArcaTax supports only returns where these are No or zero."),
    ])

    k = result["schedule_k"]
    k_entries = [_e(f"Line {n}, {label}", k[n]) for n, label in K_LABELS.items() if k.get(n)]
    q = result["schedule_k_17d_199a"]
    k_entries.append(_e("Line 17d, section 199A statement", f"QBI {_n(q['qbi'])}; W-2 wages {_n(q['w2_wages'])}; "
                        f"UBIA {_n(q['ubia'])}; SSTB {'yes' if q['sstb'] else 'no'}"))
    if not any(e["where"].startswith("Line 18,") for e in k_entries):
        k_entries.append(_e("Line 18, Income (loss) reconciliation", k["18"]))
    add("Schedule K", k_entries)

    for k1 in result["k1s"]:
        bx = k1["boxes"]
        v = bx["17V"]
        entries = [
            _e("Item D, corporation's total shares (beginning / end)",
               f"{_n(k1['item_d_total_shares']['beginning'])} / {_n(k1['item_d_total_shares']['end'])}"),
            _e("Item G, current year allocation percentage", k1["item_g_allocation_pct"] + "%",
               "ArcaTax convention (4 decimals); confirm with a preparer." if k1["item_g_note"] else ""),
            _e("Item H, shareholder's shares (beginning / end)",
               f"{_n(k1['item_h_shares']['beginning'])} / {_n(k1['item_h_shares']['end'])}"),
            _e("Item I, loans from shareholder (beginning / end)", "0 / 0"),
        ]
        entries += [_e(label if box in ("16C", "16D", "17A") else f"Box {box}, {label}", bx[box])
                    for box, label in K1_BOXES if bx.get(box)]
        entries.append(_e("Box 17 code V, section 199A information (attach statement)",
                          f"QBI {_n(v['qbi'])}; W-2 wages {_n(v['w2_wages'])}; UBIA {_n(v['ubia'])}; "
                          f"SSTB {'yes' if v['sstb'] else 'no'}"))
        add(f"Schedule K-1 for '{k1['nickname']}'", entries,
            "You write this shareholder's name, identifying number and address in Part II.")

    related_forms(result, add)

    if result.get("schedule_l"):
        L = result["schedule_l"]
        add("Schedule L (books)", [_e(f"Line {n}, {label} (beginning / end)",
                                      f"{_n(L['beginning'][n])} / {_n(L['end'][n])}")
                                   for n, label in L_LINES if L["beginning"][n] or L["end"][n]])
    if result.get("schedule_m1"):
        m1 = result["schedule_m1"]
        add("Schedule M-1", [_e(f"Line {n}, {label}", m1[n]) for n, label in M1_LINES])
    m2 = result["schedule_m2"]
    add("Schedule M-2, column (a) accumulated adjustments account",
        [_e(f"Line {n}, {label}", m2["a"][n]) for n, label in M2_LINES],
        "Columns (b) and (c) are 0 (not supported otherwise).")
    if any(m2["d"].values()):
        add("Schedule M-2, column (d) other adjustments account",
            [_e(f"Line {n}", v) for n, v in m2["d"].items()])

    add("Not computed by ArcaTax", [_e(t, "") for t in g["not_computed"]] + [_e(g["state_returns"], "")])

    filing, title = filing_block(s, rules, header["title"])
    # Scrub everything built from the user's data. The filing block is fixed text from the rules file (it holds
    # IRS phone and fax numbers that the scrubber would otherwise redact).
    out = {**header, "title": title, **deep_scrub({"sections": sections, "warnings": result["warnings"]}),
           "filing": filing}
    out["markdown"] = render_markdown(out)
    return out


def _address(rules: dict[str, Any], s: BusinessReturnState) -> str:
    w = rules["where_to_file"]
    st, assets = s.profile.principal_state, s.profile.total_assets_end_of_year or 0
    if st == "foreign":
        return w["foreign_or_territory"]
    if st in w["group_west"]["states"]:
        return w["group_west"]["any"]
    small = assets < w["assets_threshold"] and not s.profile.files_schedule_m3
    return w["group_east"]["under_10m_no_m3" if small else "otherwise"]


def render_markdown(g: dict[str, Any]) -> str:
    out = [f"# {g['title']}", "", f"> {g['line_numbers_note']}", "", g["arcatax_does_not_file"], ""]
    f = g["filing"]
    if f["status"] == "efile_required":
        w = f["waiver"]
        out += ["## How to file", "", f["how_to_file"], "", "Hardship waiver (for this tax year only):", "",
                f"- {w['request'].capitalize()}, headed \"{w['heading']}\", sent {w['timing']}.",
                f"- Mail: {w['mail_to']}. Fax: {w['fax']}. Questions: {w['help']}.",
                f"- {w['caveat']}", ""]
    else:
        out += ["## How to file (paper is permitted)", "", f"- Mailing address: {f['mailing_address']}",
                f"- Due date: {f['due_date']}", f"- {f['extension']}", f"- You write: {f['you_write']}",
                f"- {f['k1_copies']}", ""]
    for sec in g["sections"]:
        out += [f"## {sec['title']}", ""]
        if sec.get("note"):
            out += [f"_{sec['note']}_", ""]
        out += ["| Where | Enter | Note |", "|---|---|---|"]
        out += [f"| {e['where']} | {e['enter']} | {e.get('note', '')} |" for e in sec["entries"]]
        out.append("")
    if g["warnings"]:
        out += ["## Warnings", ""] + [f"- {w}" for w in g["warnings"]] + [""]
    return "\n".join(out)
