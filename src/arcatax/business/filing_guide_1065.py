"""Filing guide for Form 1065: line-by-line values for the return and each partner's Schedule K-1. ArcaTax never files.

Built only from ``compute_1065`` output, the stored inputs and the rules file, like the Form 1120-S guide.
"""

from __future__ import annotations

from typing import Any

from ..core.privacy import deep_scrub
from .filing_guide import _e, _n, filing_block, related_forms, render_markdown
from .schema import BusinessReturnState

PAGE1 = {
    "1a": "Gross receipts or sales", "1b": "Returns and allowances", "1c": "Balance", "2": "Cost of goods sold (Form 1125-A)",
    "3": "Gross profit", "4": "Ordinary income from other partnerships, estates and trusts", "5": "Net farm profit (loss)",
    "6": "Net gain (loss) from Form 4797", "7": "Other income (loss) (attach statement)", "8": "Total income (loss)",
    "9": "Salaries and wages (other than to partners)", "10": "Guaranteed payments to partners", "11": "Repairs and maintenance",
    "12": "Bad debts", "13": "Rent", "14": "Taxes and licenses", "15": "Interest",
    "16a": "Depreciation (your Form 4562 figure)", "16b": "Depreciation reported elsewhere", "16c": "Line 16a less line 16b",
    "17": "Depletion", "18": "Retirement plans", "19": "Employee benefit programs",
    "20": "Energy efficient commercial buildings deduction", "21": "Other deductions (attach statement)",
    "22": "Total deductions", "23": "Ordinary business income (loss)", "28": "Total balance due",
}
K = {
    "1": "Ordinary business income (loss)", "2": "Net rental real estate income (loss)", "3c": "Other net rental income (loss)",
    "4a": "Guaranteed payments for services", "4b": "Guaranteed payments for capital", "4c": "Total guaranteed payments",
    "5": "Interest income", "6a": "Ordinary dividends", "6b": "Qualified dividends", "7": "Royalties",
    "8": "Net short-term capital gain (loss)", "9a": "Net long-term capital gain (loss)", "12": "Section 179 deduction", "13a": "Cash contributions",
    "14a": "Net earnings (loss) from self-employment", "18a": "Tax-exempt interest income", "18b": "Other tax-exempt income",
    "18c": "Nondeductible expenses", "19a": "Distributions of cash and marketable securities", "20a": "Investment income",
}
BOXES = {
    **{n: f"Box {n}, {K[n]}" for n in ("1", "2", "4a", "4b", "4c", "5", "6a", "6b", "7", "8", "9a", "12")},
    "3": "Box 3, Other net rental income (loss)", "13A": "Box 13 code A, cash contributions",
    "14A": "Box 14 code A, net earnings (loss) from self-employment", "18C": "Box 18 code C, nondeductible expenses",
    "19A": "Box 19 code A, distributions", "20A": "Box 20 code A, investment income",
}
L = {
    "1": "Cash", "2a": "Trade notes and accounts receivable", "2b": "Less allowance for bad debts", "3": "Inventories",
    "4": "U.S. Government obligations", "5": "Tax-exempt securities", "6": "Other current assets", "7a": "Loans to partners",
    "7b": "Mortgage and real estate loans", "8": "Other investments", "9a": "Buildings and other depreciable assets",
    "9b": "Less accumulated depreciation", "10a": "Depletable assets", "10b": "Less accumulated depletion", "11": "Land",
    "12a": "Intangible assets", "12b": "Less accumulated amortization", "13": "Other assets", "14": "Total assets",
    "15": "Accounts payable", "16": "Mortgages, notes, bonds payable in less than 1 year", "17": "Other current liabilities",
    "18": "All nonrecourse loans", "19a": "Loans from partners", "19b": "Mortgages, notes, bonds payable in 1 year or more",
    "20": "Other liabilities", "21": "Partners' capital accounts", "22": "Total liabilities and capital",
}
M1 = {
    "1": "Net income (loss) per books", "2": "Income on Schedule K not recorded on books", "3": "Guaranteed payments",
    "4a": "Expenses on books not on Schedule K: depreciation", "4b": "Travel and entertainment", "5": "Add lines 1 through 4",
    "6a": "Tax-exempt interest", "7a": "Deductions on Schedule K not charged against book income: depreciation",
    "8": "Add lines 6 and 7", "9": "Income (loss) (Analysis of Net Income, line 1)",
}
M2 = {
    "1": "Balance at beginning of year", "2a": "Capital contributed: cash", "2b": "Capital contributed: property",
    "3": "Net income (loss)", "4": "Other increases", "5": "Add lines 1 through 4", "6a": "Distributions: cash",
    "6b": "Distributions: property", "7": "Other decreases (guaranteed payments and nondeductible expenses)",
    "8": "Add lines 6 and 7", "9": "Balance at end of year",
}
ITEM_L = {"beginning": "Beginning capital account", "contributed": "Capital contributed during the year",
          "net_income": "Current-year net income (loss)", "other": "Other increase (decrease) (attach explanation)",
          "distributions": "Withdrawals and distributions", "ending": "Ending capital account"}
ITEM_K1 = {"nonrecourse": "Nonrecourse", "qualified_nonrecourse": "Qualified nonrecourse financing", "recourse": "Recourse"}
KIND = {"general_partnership": "1a, Domestic general partnership", "limited_partnership": "1b, Domestic limited partnership",
        "llc": "1c, Domestic limited liability company", "llp": "1d, Domestic limited liability partnership"}
CLASS = {"general_partner_or_llc_member_manager": "General partner or LLC member-manager",
         "limited_partner_or_other_llc_member": "Limited partner or other LLC member"}


def _199a(z: dict[str, Any]) -> str:
    return f"QBI {_n(z['qbi'])}; W-2 wages {_n(z['w2_wages'])}; UBIA {_n(z['ubia'])}; SSTB {'yes' if z['sstb'] else 'no'}"


def build_guide_1065(s: BusinessReturnState, r: dict[str, Any], rules: dict[str, Any]) -> dict[str, Any]:
    g = rules["filing_guide"]
    header = {
        "title": f"Form 1065 filing guide, tax year {s.tax_year}, for '{s.profile.nickname}'",
        "line_numbers_note": g["line_numbers_note"],
        "arcatax_does_not_file": "ArcaTax does not file returns, on paper or electronically. It computed these figures on your "
                                 "computer; a tax professional should review them before filing.",
    }
    if s.efile_screen is None:
        return {**header, "status": "efile_screen_needed",
                "message": "Run the e-file mandate screen first (screen_efile_mandate). It decides whether this return may be "
                           "filed on paper at all, so the guide waits for it."}
    sections: list[dict[str, Any]] = []

    def add(title: str, entries: list[dict[str, Any]], note: str = "") -> None:
        sections.append({"title": title, "entries": entries, **({"note": note} if note else {})})

    def lines(labels: dict[str, str], values: dict[str, Any], always: tuple[str, ...] = ()) -> list[dict[str, Any]]:
        return [_e(f"Line {n}, {label}", values[n]) for n, label in labels.items() if values[n] or n in always]

    method = s.profile.accounting_method
    b = r["schedule_b"]
    q4 = b["q4_answer_yes"]
    final = r["page1_lines_2_3_final"]
    page1 = [] if q4 is True else [_e("Item F, total assets", s.profile.total_assets_end_of_year)]
    page1 += [_e("Item H, accounting method", method.value if method else "answer from your books"),
              _e("Item I, number of Schedules K-1", r["item_i_number_of_k1s"])]
    page1 += lines(PAGE1, r["page1"], ("1a", "1c", "3", "8", "22", "23") + (() if final else ("2",)))
    if not final:
        for e in page1:
            if e["where"].startswith(("Line 2,", "Line 3,")):
                e["note"] = "NOT FINAL: the inventory question is unanswered, so cost of goods sold is not computed."
    add("Form 1065, page 1", page1)
    if r["line21_statement"]:
        add("Line 21 statement (other deductions)",
            [_e(x["description"], x["deducted"], f"entered {_n(x['entered'])}" if x["entered"] != x["deducted"] else "")
             for x in r["line21_statement"]])

    add("Schedule B", [
        _e("Question 1, type of entity", "check " + KIND[b["q1"]]),
        _e("Question 2a, entity owning 50% or more", "No"),
        _e("Question 2b, individual owning 50% or more", "Yes" if b["q2b"] else "No, unless the note applies",
           "Attach Schedule B-1." if b["q2b"] else "Count what family members and their entities own as well: see the "
                                                    "instructions for constructive ownership. If that makes it Yes, attach "
                                                    "Schedule B-1."),
        _e("Question 4, total receipts (under $250,000?)", b["q4_total_receipts"]),
        _e("Question 4, total assets at year end (under $1 million?)", b["q4_total_assets"]),
        _e("Question 4 answer", {True: "Yes", False: "No", None: "unknown: see the warnings"}[q4],
           "Yes means Schedules L, M-1 and M-2, item F, and item L of the K-1s are not required."),
        _e("Questions 3b, 5, 6, 10a, 10b, 10c and 14", "No", "From your answers: ArcaTax supports only returns where these are "
                                                              "No."),
        _e("Question 33 and the partnership representative", "you decide", g["representative"]),
    ], g["questions_for_you"])
    if r["schedule_b1"]:
        add("Schedule B-1, Part II (individuals owning 50% or more)",
            [_e(f"'{x['nickname']}', maximum percentage owned", x["maximum_percentage"] + "%") for x in r["schedule_b1"]],
            "You write each person's name, identifying number and country of citizenship.")

    k = r["schedule_k"]
    add("Schedule K", [*lines(K, k, ("1",)),
                       _e("Line 20c, section 199A statement", _199a(r["schedule_k_20c_199a"]))])
    w = r["self_employment_worksheet"]
    add("Worksheet for line 14a (keep for your records)", [_e(f"Line {n}", v) for n, v in w.items()])
    an = r["analysis"]
    add("Analysis of Net Income (Loss) per Return",
        [_e("Line 1, net income (loss)", an["1"])]
        + [_e(f"Line {n}, {who}, individual ({col})", an[n][col]) for n, who in (("2a", "general partners"),
                                                                                   ("2b", "limited partners"))
           for col in ("active", "passive") if an[n][col]], an.get("note", ""))

    for k1 in r["k1s"]:
        j = k1["item_j"]
        entries = [_e("Final K-1 box", "check")] if k1["final_k1"] else []
        entries += [_e("Item G", "check " + CLASS[k1["item_g"]]), _e("Item H1", "check Domestic partner"),
                    _e("Item I1, type of entity", k1["item_i1"])]
        entries += [_e(f"Item J, {n} (beginning / ending)", f"{j['beginning'][n]}% / {j['ending'][n]}%")
                    for n in ("profit", "loss", "capital")]
        if j["decrease_due_to"]:
            entries.append(_e("Item J, decrease is due to", "check " + j["decrease_due_to"].capitalize()))
        debts = k1["item_k1"]
        if debts["beginning"] and debts["ending"]:
            entries += [_e(f"Item K1, {label} (beginning / ending)", f"{_n(debts['beginning'][n])} / {_n(debts['ending'][n])}")
                        for n, label in ITEM_K1.items()]
        else:
            entries.append(_e("Item K1, share of liabilities", "missing", "Enter this partner's share of the debts at both "
                                                                            "dates."))
        if k1["item_l"] and q4 is not True:
            entries += [_e(f"Item L, {label}", k1["item_l"][n]) for n, label in ITEM_L.items()]
        entries.append(_e("Item M, contributed property with a built-in gain or loss", "No"))
        entries += [_e(label, k1["boxes"][n]) for n, label in BOXES.items() if k1["boxes"][n] or n == "1"]
        entries.append(_e("Box 20 code Z, section 199A information (attach statement)", _199a(k1["boxes"]["20Z"])))
        add(f"Schedule K-1 for '{k1['nickname']}'", entries,
            "You write this partner's name, identifying number and address in Part II. Answer item K3 (guarantees of the debts) "
            "yourself.")

    related_forms(r, add)
    if r["schedule_l"]:
        a, z = r["schedule_l"]["beginning"], r["schedule_l"]["end"]
        add("Schedule L (books)", [_e(f"Line {n}, {label} (beginning / end)", f"{_n(a[n])} / {_n(z[n])}")
                                   for n, label in L.items() if a[n] or z[n]])
    if r["schedule_m1"]:
        add("Schedule M-1", lines(M1, r["schedule_m1"], tuple(M1)))
    if r["schedule_m2"] and q4 is not True:
        add("Schedule M-2", lines(M2, r["schedule_m2"], tuple(M2)))
        if r["schedule_m2"]["7"]:
            add("Schedule M-2 line 7 statement (other decreases)",
                [_e(label, k[n]) for label, n in (("Guaranteed payments", "4c"), ("Nondeductible expenses", "18c")) if k[n]])
    add("Not computed by ArcaTax", [_e(t, "") for t in (*g["not_computed"], g["state_returns"])])

    filing, title = filing_block(s, rules, header["title"])
    # The filing block and the rules text hold IRS phone numbers, so only what comes from the user's data is scrubbed.
    out = {**header, "title": title, **deep_scrub({"sections": sections, "warnings": r["warnings"]}), "filing": filing}
    out["markdown"] = render_markdown(out)
    return out
