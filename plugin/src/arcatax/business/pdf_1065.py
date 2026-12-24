"""What goes in each field of the official 2026 Form 1065 and Schedule K-1 (Form 1065). Figures and the checkboxes that follow
from the user's own answers only; names, numbers, addresses, the partnership representative and signatures stay blank."""

from __future__ import annotations

from typing import Any

from .pdf_forms import _whole, add_4562, add_attachments, attachments_common, write_forms
from .schema import AccountingMethod, BusinessReturnState

ALWAYS = {"p1": {"1a", "1c", "3", "8", "22", "23"}, "k": {"1"}, "l": {"14", "22"}, "m1": {"1", "5", "8", "9"},
          "m2": {"1", "5", "8", "9"}}
NETS = {"2b": "2a", "9b": "9a", "10b": "10a", "12b": "12a"}   # Schedule L: cost less allowance, in columns (b) and (d)


def form_values(s: BusinessReturnState, r: dict[str, Any]) -> dict[str, str]:
    out: dict[str, str] = {"p1.I": str(r["item_i_number_of_k1s"])}

    def put(group: str, lines: dict[str, Any]) -> None:
        for line, v in lines.items():
            if v or line in ALWAYS.get(group, ()):
                out[f"{group}.{line}"] = _whole(v)

    b = r["schedule_b"]
    full = b["q4_answer_yes"] is not True                      # Yes: item F, Schedules L, M-1, M-2 and item L are not required
    if full and s.profile.total_assets_end_of_year is not None:
        out["p1.F"] = _whole(s.profile.total_assets_end_of_year)
    if s.profile.accounting_method in (AccountingMethod.CASH, AccountingMethod.ACCRUAL):   # "Other" needs words
        out[f"h.{s.profile.accounting_method.value}"] = "x"
    put("p1", r["page1"])
    out[f"b1.{b['q1']}"] = "x"
    out["b2a.no"] = "x"
    if b["q2b"]:                                               # a No also depends on what family members own: the user's answer
        out["b2b.yes"] = "x"
    if b["q4_answer_yes"] is not None:
        out["b4.yes" if b["q4_answer_yes"] else "b4.no"] = "x"
    put("k", r["schedule_k"])
    an = r["analysis"]
    out["an.1"] = _whole(an["1"])
    put("an", {f"{n}.{col}": an[n][col] for n in ("2a", "2b") for col in ("active", "passive")})
    if r["schedule_l"]:
        for when, inner, outer in (("beginning", "a", "b"), ("end", "c", "d")):
            col = r["schedule_l"][when]
            for line, v in col.items():
                if v or line in ALWAYS["l"]:
                    gross = line in NETS or line in NETS.values()
                    out[f"l.{line}.{inner if gross else outer}"] = _whole(v)
            for contra, cost in NETS.items():
                if col[contra] or col[cost]:
                    out[f"l.{contra}.{outer}"] = _whole(col[cost] - col[contra])
    if r["schedule_m1"]:
        m = dict(r["schedule_m1"])
        m["4"], m["6"], m["7"] = m["4a"] + m["4b"], m.pop("6a"), m.pop("7a")                # the amount columns
        put("m1", m)
    if r["schedule_m2"] and full:
        put("m2", r["schedule_m2"])
        if r["schedule_m2"]["7"]:
            out["m2.7.text"] = "See attached statement"              # the line is too short for the items themselves
    return out


def k1_values(k1: dict[str, Any], show_item_l: bool) -> dict[str, str]:
    out = {"G.general" if k1["item_g"].startswith("general") else "G.limited": "x", "H1.domestic": "x", "M.no": "x",
           "I1": k1["item_i1"]}
    if k1["final_k1"]:
        out["final"] = "x"
    j = k1["item_j"]
    out.update({f"J.{n}.{when}": j[when][n] for n in ("profit", "loss", "capital") for when in ("beginning", "ending")})
    if j["decrease_due_to"]:
        out[f"J.{j['decrease_due_to']}"] = "x"
    for when, debts in k1["item_k1"].items():
        out.update({f"K1.{n}.{when}": _whole(v) for n, v in (debts or {}).items()})
    if k1["item_l"] and show_item_l:
        out.update({f"L.{n}": _whole(v) for n, v in k1["item_l"].items()})
    coded: dict[str, list[tuple[str, str]]] = {}
    for box, v in k1["boxes"].items():
        if box == "20Z":
            coded.setdefault("20", []).append(("Z*", "STMT"))            # the figures go on the attached statement
        elif v and box[-1].isupper():
            coded.setdefault(box[:-1], []).append((box[-1], _whole(v)))
        elif v or box == "1":
            out[f"box.{box}"] = _whole(v)
    for box, items in coded.items():
        for i, (code, amount) in enumerate(items, 1):
            out[f"box.{box}.{i}.code"], out[f"box.{box}.{i}.amount"] = code, amount
    return out


def attachments(r: dict[str, Any]) -> list[str]:
    out = ["A section 199A statement for Schedule K line 20c and for each Schedule K-1 (box 20, code Z)"]
    if r["schedule_b1"]:
        out.append("Schedule B-1 (a partner owns 50% or more)")
    if r["line21_statement"]:
        out.append("The line 21 statement (other deductions)")
    if r["page1"]["7"]:
        out.append("A statement for line 7 (other income)")
    if any(k1["item_l"] and k1["item_l"]["other"] for k1 in r["k1s"]):
        out.append("An explanation of item L 'Other increase (decrease)' for each Schedule K-1 that has one")
    if r["schedule_m2"] and r["schedule_m2"]["7"] and r["schedule_b"]["q4_answer_yes"] is not True:
        out.append("A statement for Schedule M-2 line 7 (the amounts are in the filing guide)")
    return out + attachments_common(r, r["page1"]["16a"], ("6", "8", "13", "17", "20"))


def fill_1065_forms(s: BusinessReturnState, r: dict[str, Any], download: bool = False) -> dict[str, Any]:
    show_l = r["schedule_b"]["q4_answer_yes"] is not True
    out = write_forms(s, "1065", form_values(s, r),
                      [(k["partner_id"], k["nickname"], k1_values(k, show_l)) for k in r["k1s"]], download)
    return {**add_attachments(s, r, add_4562(s, r, out, download), download), "still_to_attach": attachments(r),
            "left_blank": ["Names, EIN, SSNs, addresses, dates, bank details and signatures",
                           "The partnership representative on page 4, and every Schedule B question except 1, 2a, 2b (if Yes) and 4",
                           "Form 1065 items A to E, G, J and K, and Schedule K line 14c",
                           "Schedule K-1 items A to F and K3"]}
