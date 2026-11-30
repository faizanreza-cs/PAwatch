"""Draw a synthetic list as a PDF (or a workbook) in the layouts payers actually use.

* **three**: "Procedures and services | Additional information | CPT or HCPCS codes", the
  header repeated on every page, codes four to a line, labels and notes in the codes column,
  plan exclusions under the service name, and a page of delegated group numbers before the
  table (numbers that look like codes and aren't).
* **numbered**: "Procedure name/description | CPT codes", numbered rows, comma lists, one row
  effective only from a later date.
* **vendor**: "Category | Subcategory/notes | Codes", how-to-submit text naming the vendor, the
  header printed once (later pages carry its columns).
* **code_table**: "Code | Description | Requirement", one code per row.
* **sheet**: a workbook: Code, Description, Prior authorization, Vendor, Effective date.

Every page says it is synthetic, and the plans are fictional.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import inch
from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from pawatch.synth.truth import DELEGATED_GROUPS, EMPLOYER_PLANS, ICD10, Item, Plan

BANNER = "SYNTHETIC - a fictional plan's list, made to test PAwatch. Not a real payer document."
BODY = ParagraphStyle("body", fontName="Helvetica", fontSize=8.5, leading=11)
HEAD = ParagraphStyle("head", parent=BODY, fontName="Helvetica-Bold")
TITLE = ParagraphStyle("title", fontName="Helvetica-Bold", fontSize=15, leading=19)
VENDOR_TEXT = {
    "eviCore": "eviCore healthcare manages these requests. Submit at the eviCore portal or "
    "call 888-693-3211, Monday - Friday.",
    "Carelon": "Carelon Medical Benefits Management reviews these requests. Call 800-252-2021.",
    "Cohere": "Managed by Cohere. Please submit authorizations through the Cohere portal.",
    "Evolent": "Evolent will manage all prior authorization requests. Requests can be "
    "submitted via Evolent's website.",
}
DESCRIPTION = {  # plain words for the code table's description column (no CPT descriptors)
    "Knee and hip replacement": "Joint replacement",
    "Spine surgery": "Spine procedure",
    "Advanced imaging": "Imaging study",
    "Sleep studies": "Sleep study",
    "Genetic testing": "Genetic test",
    "Durable medical equipment": "Equipment item",
    "Radiation therapy": "Radiation treatment",
    "Cardiac procedures": "Heart procedure",
    "Bariatric surgery": "Weight loss surgery",
    "Pain management": "Pain procedure",
    "Home health care": "Home health visit",
    "Outpatient therapy": "Therapy visit",
    "Injectable medications": "Injectable drug",
    "Transplant services": "Transplant service",
    "Vein procedures": "Vein procedure",
    "Neurostimulators": "Stimulator device",
    "Cosmetic and reconstructive procedures": "Reconstructive procedure",
    "Prosthetics": "Prosthetic device",
    "Office visits": "Office visit",
    "Private duty nursing": "Nursing service",
}


def _p(text: str, style: ParagraphStyle = BODY) -> Paragraph:
    return Paragraph(text, style)


def _decorate(form: str) -> Any:
    def draw(canvas: Any, doc: Any) -> None:
        canvas.saveState()
        canvas.setFont("Helvetica-Bold", 7.5)
        canvas.setFillColor(colors.HexColor("#9a1c1c"))
        canvas.drawString(0.5 * inch, 10.72 * inch, BANNER)
        canvas.setFillColor(colors.black)
        canvas.setFont("Helvetica", 6.5)
        canvas.drawString(
            0.5 * inch,
            0.45 * inch,
            "CPT® is a registered trademark of the American Medical Association.",
        )
        canvas.drawString(0.5 * inch, 0.33 * inch, form)
        canvas.drawRightString(8.0 * inch, 0.33 * inch, str(doc.page))
        canvas.restoreState()

    return draw


def _ruled(data: list[list[Any]], widths: list[float], repeat: int) -> Table:
    t = Table(data, colWidths=widths, repeatRows=repeat, splitByRow=1)
    t.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LINEBELOW", (0, 0), (-1, -1), 0.6, colors.HexColor("#555555")),
        ("LINEABOVE", (0, 0), (-1, 0), 0.6, colors.HexColor("#555555")),
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e8edf3")),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
    ]))  # fmt: skip
    return t


def _grid(codes: list[str], per_line: int = 4) -> str:
    rows = [codes[i : i + per_line] for i in range(0, len(codes), per_line)]
    return "<br/>".join("&nbsp;&nbsp;&nbsp;".join(r) for r in rows)


def _intro(plan: Plan, effective: str, revision: str) -> list[Any]:
    return [
        _p(f"{plan.name} {plan.product} prior authorization requirements", TITLE),
        Spacer(1, 6),
        _p(f"Effective date: {effective}", HEAD),
        _p(f"Revision date: {revision}"),
        Spacer(1, 8),
        _p("This list shows the services and codes that need prior authorization before they "
           "are provided. Submit requests online or call 800-555-0199. Mail written requests "
           "to P.O. Box 14601, Lexington, KY 40512-4601."),
        Spacer(1, 10),
    ]  # fmt: skip


def _three(plan: Plan) -> list[Any]:
    out: list[Any] = [_p("Delegated plans", HEAD), _p(
        "In some instances we delegate prior authorization to a care provider group. The "
        "following groups are delegated to Example Medical Group: " + ", ".join(DELEGATED_GROUPS)
    ), PageBreak()]  # fmt: skip
    head = [
        _p("Procedures and services", HEAD),
        _p("Additional information", HEAD),
        _p("CPT® or HCPCS codes and/or how to obtain prior authorization", HEAD),
    ]
    data: list[list[Any]] = [head]
    by_cat: dict[str, list[Item]] = {}
    for it in plan.items:
        by_cat.setdefault(it.category, []).append(it)
    for cat, items in by_cat.items():
        first = items[0]
        req = {
            "prior_auth": "Prior authorization required",
            "notification": "Notification required",
            "exempt": "Prior authorization is not required",
        }[first.requirement]
        if first.vendor:
            req += "<br/><br/>" + VENDOR_TEXT[first.vendor]
        cells: list[str] = []
        if cat == "Private duty nursing":
            cells.append(
                "Prior authorization is only required for procedure T1000 for the "
                "specific employer group plan codes listed below:"
            )
            cells.append(_grid(EMPLOYER_PLANS))
        elif first.requirement == "exempt":
            cells.append("Prior authorization is not required for the following codes:")
            cells.append(_grid(first.codes))
        else:
            for it in items:
                if it.label:
                    cells.append(f"<b>{it.label}</b>")
                cells.append(_grid(it.codes))
            if cat == "Cosmetic and reconstructive procedures":
                cells.append(
                    "*Prior authorization is not required for the following diagnosis codes:"
                )
                cells.append(_grid(ICD10))
        name = f"{cat}<br/><br/>Plan exclusions:<br/>Example Advantage (HMO-POS)"
        data.append([_p(name), _p(req), _p("<br/>".join(cells))])
    out.append(_ruled(data, [1.9 * inch, 1.6 * inch, 3.6 * inch], 1))
    return out


def _numbered(plan: Plan) -> list[Any]:
    data: list[list[Any]] = [
        [_p(""), _p("Procedure name/description", HEAD), _p("CPT codes", HEAD)]
    ]
    for n, it in enumerate(plan.items, 1):
        codes = ", ".join(it.codes)
        if it.row_effective:
            codes += " - precertification required effective February 1, 2027"
        if it.requirement == "notification":
            codes += "<br/>Notification only"
        data.append([_p(f"{n}."), _p(it.category), _p(codes)])
    return [_ruled(data, [0.35 * inch, 3.2 * inch, 3.55 * inch], 1)]


def _vendor(plan: Plan) -> list[Any]:
    data: list[list[Any]] = [
        [_p("Category", HEAD), _p("Subcategory/notes", HEAD), _p("Codes", HEAD)]
    ]
    for it in plan.items:
        notes = it.label
        if it.vendor:
            notes = (notes + "<br/>" if notes else "") + VENDOR_TEXT[it.vendor]
        if it.requirement == "notification":
            notes = (notes + "<br/>" if notes else "") + "Notification only"
        data.append([_p(it.category), _p(notes), _p(", ".join(it.codes))])
    return [_ruled(data, [2.0 * inch, 2.6 * inch, 2.5 * inch], 0)]


def _code_table(plan: Plan) -> list[Any]:
    data: list[list[Any]] = [
        [_p("Code", HEAD), _p("Description", HEAD), _p("Prior authorization required", HEAD)]
    ]
    for it in plan.items:
        word = {
            "prior_auth": "Prior authorization",
            "notification": "Notification only",
            "exempt": "Not required",
        }[it.requirement]
        for c in it.codes:
            data.append([_p(c), _p(DESCRIPTION.get(it.category, it.category)), _p(word)])
    return [_ruled(data, [1.2 * inch, 3.4 * inch, 2.5 * inch], 1)]


def pdf(plan: Plan, path: Path, effective: str, revision: str) -> None:
    story = _intro(plan, effective, revision)
    story += {"three": _three, "numbered": _numbered, "vendor": _vendor,
              "code_table": _code_table}[plan.layout](plan)  # fmt: skip
    form = f"SYN-{plan.layout.upper()}-26-00416-QRG_{revision.replace(' ', '')[:8]}"
    doc = SimpleDocTemplate(str(path), pagesize=letter, leftMargin=0.5 * inch,
                            rightMargin=0.5 * inch, topMargin=0.6 * inch,
                            bottomMargin=0.65 * inch,
                            title=f"{plan.name} prior authorization list (synthetic)")  # fmt: skip
    deco = _decorate(form)
    doc.build(story, onFirstPage=deco, onLaterPages=deco)


def sheet(plan: Plan, path: Path, effective: str) -> None:
    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    ws.title = "PA codes"
    ws.append(["Code", "Description", "Prior authorization", "Vendor", "Effective date"])
    for it in plan.items:
        word = {
            "prior_auth": "Prior authorization",
            "notification": "Notification only",
            "exempt": "Not required",
        }[it.requirement]
        for c in it.codes:
            ws.append([c, DESCRIPTION.get(it.category, it.category), word,
                       it.vendor or "", effective])  # fmt: skip
    wb.save(path)
