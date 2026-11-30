# PAwatch

*Know which of your codes need prior authorization at each health plan, and the day that
changes, with the page that proves it.*

![Python](https://img.shields.io/badge/python-3.11%2B-blue)
![License](https://img.shields.io/badge/license-Apache%202.0-blue)

## Overview

Every health plan publishes the procedure codes it requires prior authorization (PA) for, and
changes the list several times a year. UnitedHealthcare's Medicare Advantage list came out with
effective dates of 1 July, 1 September and 1 October 2026; Humana has already posted the list
that takes effect on 1 January 2027. A practice or billing team that misses a change finds out
when the claim is denied.

Since 31 March 2026, CMS rule 0057-F requires Medicare Advantage, Medicaid, CHIP and ACA exchange
plans to post their list of services that need PA. The lists are PDFs and spreadsheets, in every
layout there is. PAwatch reads them into one table, by code, plan and line of business; compares
each version with the last; and says what changes, before it takes effect.

**Status:** in development. The extraction engine reads real lists from three national payers;
the change feed, alerts, web app and API come next.

## How a list becomes rows

1. **Read the page.** Every word comes from the PDF's text layer with its position (a workbook
   is read row by row the same way).
2. **Find the table.** A header that names a codes column ("CPT codes", "Codes", "CPT® or HCPCS
   codes and/or how to obtain prior authorization") beside a service column sets the columns,
   even when the header runs over three lines. A code is only ever read from the codes column,
   so the numbers around it (delegated group IDs, employer plan numbers, phone numbers, ZIP
   codes, ICD-10 exceptions) are never taken for codes.
3. **Find the rows.** In a ruled table, a row is the space between two rules that holds a
   service name; otherwise, a numbered item or a service name level with its codes. A page
   without a header carries the last one's columns when its codes line up under them.
4. **Read what each code needs.** Prior authorization, notification only, or site-of-service
   review; the vendor that manages it (eviCore, Carelon, Cohere, Evolent…); notes such as "not
   required for the following codes" and dates on the row ("effective February 1, 2027").
5. **Score.** Each row starts at 1.0 and loses confidence for named reasons (a code inside a
   sentence, a row with no service name, a code listed as both required and not); rows under
   0.75 wait for review.

## First results

| List | Pages | Codes read | Notes |
|---|---|---|---|
| UnitedHealthcare Medicare Advantage, effective 1 Oct 2026 | 30 | 683 distinct | a three-line header, codes four to a line, employer group plan numbers skipped |
| Aetna precertification list, updated 1 Dec 2026 | 48 | 585 distinct | numbered rows; a code required "effective February 1, 2027" keeps that date |
| Humana Medicare Advantage, effective 1 Jan 2027 | 39 | 2,638 distinct | the header printed once; how-to-submit text names the vendor (Cohere, Evolent) |

These are first runs; their audit (rows checked by eye against the page) comes with the change
feed.

**Synthetic corpus:** five fictional plans in the five layouts above (and a workbook), two
versions each, with an answer key and the traps real lists contain. Every code is read with the
right requirement, no trap number is read as a code, and all 36 changes between versions are
found. The corpus was written alongside the reader, so it is a regression check; accuracy on
real lists is measured by audit.

## Quickstart

```bash
git clone https://github.com/faizanreza-cs/PAwatch && cd PAwatch
make setup
pawatch extract path/to/list.pdf --out rows.csv   # a payer's PA list into rows
pawatch inspect path/to/list.pdf --pages 5-6      # how each line is split into columns
pawatch audit path/to/list.pdf --n 60             # accepted rows beside their source line
make eval                                         # the synthetic corpus and its scores
```

## Codes and CPT

CPT® is a registered trademark of the American Medical Association. PAwatch reads codes as
payers publish them and never stores or shows CPT descriptors; rows carry the payer's own
service name and a link to the page.

## License

Apache License 2.0 ([`LICENSE`](LICENSE), [`NOTICE`](NOTICE)). Payer lists are public documents;
this project isn't affiliated with any payer, and nothing it shows is coverage advice: check the
payer's own document.
