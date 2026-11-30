"""What the synthetic lists say: fictional plans, their services and codes, and two versions.

Codes are real code numbers (numbers alone, no AMA descriptors) grouped the way payers group
them; plans, vendors' roles and every requirement are made up. The second version of each list
adds and removes codes, adds a service, and moves a service to a vendor, so change detection
has known answers too.
"""

from __future__ import annotations

import random
from copy import deepcopy
from dataclasses import dataclass, field
from typing import Any

# category, a plain-words description, codes (ranges as "A-B"), label groups inside the codes
SERVICES: list[dict[str, Any]] = [
    {
        "category": "Knee and hip replacement",
        "codes": ["27130", "27132", "27134", "27137", "27138", "27446", "27447", "27486", "27487"],
    },
    {
        "category": "Spine surgery",
        "codes": [
            "22551",
            "22552",
            "22554",
            "22558",
            "22612",
            "22630",
            "22633",
            "22634",
            "63030",
            "63047",
            "63048",
            "0274T",
            "0275T",
        ],
    },
    {
        "category": "Advanced imaging",
        "codes": [
            "70551-70553",
            "71250",
            "71260",
            "72141",
            "72148",
            "73221",
            "73721",
            "74177",
            "78452",
            "78815",
        ],
    },
    {"category": "Sleep studies", "codes": ["95800", "95806", "95810", "95811", "G0399"]},
    {
        "category": "Genetic testing",
        "codes": ["81162", "81163", "81211", "81408", "0101U", "0102U", "0129U", "0138U"],
    },
    {
        "category": "Durable medical equipment",
        "codes": [
            "E0470",
            "E0601",
            "E0748",
            "E0760",
            "E1390",
            "K0813",
            "K0823",
            "K0856",
            "L0631",
            "L1833",
        ],
    },
    {
        "category": "Radiation therapy",
        "codes": ["77301", "77385", "77386", "77520", "77522", "77523", "77525", "G6015"],
    },
    {
        "category": "Cardiac procedures",
        "codes": ["33206", "33207", "33208", "33249", "93653", "93656", "0408T", "0409T"],
    },
    {
        "category": "Bariatric surgery",
        "codes": ["43644", "43645", "43770", "43775", "43846", "43847"],
    },
    {
        "category": "Pain management",
        "codes": ["62321", "62323", "64479", "64483", "64490", "64493", "64633", "64635"],
    },
    {
        "category": "Home health care",
        "codes": ["G0151", "G0152", "G0153", "S9122", "S9123", "T1000"],
    },
    {
        "category": "Outpatient therapy",
        "codes": ["97110", "97112", "97116", "97140", "97530", "97535"],
    },
    {
        "category": "Injectable medications",
        "labels": {
            "Bone health": ["J0897", "J3489"],
            "Immunology": ["J0517", "J2182", "J2786"],
            "Oncology support": ["J1442", "J2506", "Q5108", "Q5111"],
        },
    },
    {
        "category": "Transplant services",
        "codes": ["32851", "32852", "33935", "38240", "38241", "47135", "50360"],
    },
    {
        "category": "Vein procedures",
        "codes": ["36465", "36466", "36470", "36471", "36475", "36478", "36482"],
    },
    {
        "category": "Cosmetic and reconstructive procedures",
        "codes": [
            "15820",
            "15821",
            "15822",
            "15823",
            "15830",
            "15847",
            "19316",
            "19318",
            "19325",
            "21120",
        ],
    },
    {
        "category": "Neurostimulators",
        "codes": ["63650", "63655", "63685", "64568", "64582", "L8679", "L8688"],
    },
    {"category": "Prosthetics", "codes": ["L5856", "L5857", "L5858", "L5973", "L5980", "L5987"]},
]
VENDORS = ["eviCore", "Carelon", "Cohere", "Evolent"]
DELEGATED_GROUPS = ["00328", "00333", "06535", "08968", "11470", "12087", "13026", "14622",
                    "17533", "91037"]  # fmt: skip
EMPLOYER_PLANS = ["12268", "12350", "12394", "12404", "15403", "15404", "15405", "15406"]
ICD10 = ["C50.011", "C50.012", "C50.111", "D05.10", "Z85.3", "Z90.11"]
EXEMPT = ["99211", "99212", "99213"]  # listed as not requiring prior authorization


@dataclass
class Item:
    category: str
    codes: list[str]
    label: str = ""
    requirement: str = "prior_auth"
    vendor: str = ""
    row_effective: str | None = None  # "effective February 1, 2027" on the row


@dataclass
class Plan:
    name: str
    layout: str  # three | numbered | vendor | code_table | sheet
    product: str
    items: list[Item] = field(default_factory=list)


PLANS = [
    ("Northwind Health Plan", "three", "Medicare Advantage"),
    ("Bluefield Care", "numbered", "Commercial"),
    ("Riverbend Health", "vendor", "Medicare Advantage"),
    ("Summit Community Plan", "code_table", "Medicaid"),
    ("Lakeshore Health", "sheet", "Exchange"),
]


def _items(rng: random.Random, layout: str) -> list[Item]:
    services = rng.sample(SERVICES, 12)
    out: list[Item] = []
    for s in services:
        vendor = rng.choice(VENDORS) if layout in ("vendor", "three") and rng.random() < 0.4 else ""
        if "labels" in s:
            for label, codes in s["labels"].items():
                out.append(Item(s["category"], list(codes), label, vendor=vendor))
            continue
        codes = sorted(rng.sample(s["codes"], max(3, len(s["codes"]) - rng.randint(0, 3))),
                       key=lambda c: s["codes"].index(c))  # fmt: skip
        req = "notification" if rng.random() < 0.12 else "prior_auth"
        out.append(Item(s["category"], codes, requirement=req, vendor=vendor))
    return out


def plans(seed: int = 7) -> list[Plan]:
    rng = random.Random(seed)
    out = [Plan(name, layout, product, _items(rng, layout)) for name, layout, product in PLANS]
    for p in out:
        if p.layout == "three":
            # codes listed as not needing PA, and a row whose numbers after a note are plans
            p.items.append(Item("Office visits", list(EXEMPT), requirement="exempt"))
            p.items.append(Item("Private duty nursing", ["T1000"]))
        if p.layout == "numbered":
            p.items[1].row_effective = "2027-02-01"
    return out


def revise(plan: Plan, seed: int) -> tuple[Plan, dict[str, list[str]]]:
    """The next version: codes added and removed, a new service, a service moved to a vendor,
    and one code that becomes required only from a later date (said on its row)."""
    rng = random.Random(seed)
    new = deepcopy(plan)
    changes: dict[str, list[str]] = {"added": [], "removed": []}
    for item in rng.sample(new.items, 3):
        if len(item.codes) > 3:
            gone = item.codes.pop(rng.randrange(len(item.codes)))
            changes["removed"].append(gone)
    used = {c for i in new.items for c in i.codes}
    spare = [s for s in SERVICES if s["category"] not in {i.category for i in new.items}
             and "codes" in s]  # fmt: skip
    extra = rng.choice(spare)
    codes = [c for c in extra["codes"][:5] if c not in used]
    new.items.append(Item(extra["category"], codes))
    changes["added"] += codes
    if new.layout in ("vendor", "three"):
        target = next(i for i in new.items if not i.vendor and not i.label)
        target.vendor = "eviCore"
    return new, changes


def answer(plan: Plan) -> list[dict[str, Any]]:
    """The rows a perfect reader returns for one list."""
    out = []
    for item in plan.items:
        for c in item.codes:
            start, _, end = c.partition("-")
            out.append({"code": start, "end": end or None, "requirement": item.requirement,
                        "category": item.category, "vendor": item.vendor,
                        "label": item.label})  # fmt: skip
    return out
