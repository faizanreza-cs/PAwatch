# PAwatch

*Know which of your codes need prior authorization at each health plan, and the day that
changes, with the page that proves it.*

![Python](https://img.shields.io/badge/python-3.11%2B-blue)
![License](https://img.shields.io/badge/license-Apache%202.0-blue)

## Overview

Every health plan publishes the procedure codes it requires prior authorization (PA) for, and
changes the list several times a year. UnitedHealthcare posted a new Medicare Advantage list
every month of 2026; Humana has already posted the list that takes effect on 1 January 2027. A
practice or billing team that misses a change finds out when the claim is denied.

Since 31 March 2026, CMS rule 0057-F has required Medicare Advantage, Medicaid, CHIP and ACA
exchange plans to post their list of services that need PA. The lists are PDFs and spreadsheets,
in every layout there is. PAwatch reads them into one table by code and plan, keeps every
version, compares each with the last, and tells you what changes for the codes you bill,
before it takes effect.

## What it found

From the lists six payers published by 30 November 2026 (29 versions of 12 lists):

| List | Versions read | Codes in the latest | Changes found |
|---|---|---|---|
| UnitedHealthcare Medicare Advantage | effective 1 Aug, 1 Sep, 1 Oct 2026 | 766 | 11 added and 69 removed |
| UnitedHealthcare commercial | 1 Sep, 1 Nov 2026 | 1,823 | 18 added and 790 removed (511 of them the outpatient-hospital site-of-service list); 6 moved between prior authorization and site-of-service review |
| UnitedHealthcare Individual & Family (exchange) | 1 Sep, 1 Oct, 1 Nov 2026 | 2,516 | 25 added and 816 removed (536 of them the outpatient-hospital site-of-service list) |
| Humana Medicare Advantage, services | 1 Jul 2026, **1 Jan 2027** | 2,652 | **28 added from 1 January 2027** (peripheral revascularization, emerging technology, BiPAP, a genetic test) |
| Humana Medicare Advantage, drugs | 1 Jul 2026, **1 Jan 2027** | 414 | 29 removed from 1 January 2027 |
| Cigna, employer and Individual & Family plans | 1 Jul, **1 Dec 2026** | 2,280 | 36 added from 1 Oct and 6 removed on 25–30 Sep 2026; **118 to be removed on 29 and 31 Dec 2026** (20 of them CPT codes deleted at year end); 3 newly marked as delegated to EviCore |
| Aetna, commercial and Medicare | updated 1 Dec 2026 | 585 | (one version so far) |
| Wellcare (Centene) Medicare Advantage, Texas | as of 31 Dec 2025 (annual CMS list) | 12,055 | (one version so far) |
| Ambetter (Centene) Marketplace, Texas | as of 31 Dec 2025 (annual CMS list) | 3,897 | (one version so far) |
| Blue Cross and Blue Shield of Texas (HCSC) Medicare Advantage | 1 Jan, 1 Apr, 1 Jul, 1 Aug, 1 Oct, **21 Dec 2026** | 1,601 | 1,528 added and 975 removed over the year (1,001 added on 1 Aug); **187 to be added and 438 removed on 21 Dec 2026**; 4 no longer marked as eviCore's from 1 Oct |
| Blue Cross and Blue Shield of Texas (HCSC) Medicaid and CHIP (STAR, CHIP, STAR Kids) | 1 Jan, 1 Apr, 1 Jun, 1 Aug, 1 Nov 2026 | 507 | 17 added on 1 Apr (8 of them sleep studies) and 379 removed, 862 codes down to 500; 9 added and 2 removed since |
| Blue Cross and Blue Shield of Texas (HCSC) commercial (fully insured and certain ASO) | effective 1 Jan 2026, updated Oct 2026 | 604 (609 from 1 Jan 2027) | 38 added and 2 removed on 1 Apr, 1 Jul and 1 Oct 2026, the dates in its Updates column; **5 to be added on 1 Jan 2027** |

- **Accuracy, checked by eye:** 60 rows drawn at random from each list's latest version were
  checked against their page. All 720 have the right code, service and requirement (prior
  authorization, notification or site-of-service review); Cigna's and Blue Cross's also have the
  right dates, and Cigna's the right plan marks. Notes reach the codes they are about:
  Humana's "Augmentative and alternative communication devices – Notification Required" applies
  to those devices, not to the rest of the DME row, and UnitedHealthcare's "\*SOS applies" to the
  codes printed with "\*", even when the note is on the next page. In 4 rows of Humana's drug
  list the drug name picks up a word from the row below.
- **Changes, checked twice:** of the 4,901 codes added or removed, 4,896 are confirmed by a
  second test, independent of how the tables were read: an added code appears nowhere in the
  earlier version's text, and a removed one nowhere in the later one's, unless the list prints a
  date that says why (Cigna and Blue Cross date their rows). The other 5 wait for review (the
  code is still mentioned in the later list, or its row is in review). Cigna's 6 past
  removals all appear in its own list of removed codes, with the dates shown. The other 17
  changes (a code that moved to another group of its row, is newly listed under a second
  service, or newly or no longer marked for a vendor) were checked by eye in both versions.
  Humana marks new requirements with "\*"; every code PAwatch finds added to its 2027 list
  carries that mark.
- **Against Blue Cross's own change logs** (1 October and 21 December 2026): PAwatch finds all
  192 codes they add, and 378 of the 388 they remove on the logged date. The lists and logs
  disagree on the other 10: 5 left the October list before the December log removed them, 4
  that the October log removed stayed in the list until December, and 1 is in none of the lists.
  The lists also differ from the logs on their own: the October list leaves out 44 codes the
  August list printed (39 of them are back on 21 December), and the December list drops 57 codes
  its log doesn't mention, most of them biosimilars (Q5116 to Q5159). PAwatch reports each list
  as printed. Its Medicaid summary of 2026 changes agrees with PAwatch on all 26 codes added and
  381 of the 382 removed; the other (E0783) is still printed in every later list.
- **Speed:** a run that finds nothing new rebuilds everything from the database in under a
  second; reading a new 30 to 150-page list takes 3 to 13 seconds.
- **Not covered:**
  - Anthem (Elevance): anthem.com's robots.txt disallows every PDF, which is how Anthem
    publishes its lists, and its provider news site disallows all crawlers. PAwatch downloads
    nothing a site's robots.txt disallows.
  - Centene's current requirements: Centene publishes them only through a lookup tool. Its
    lists here are the annual ones that CMS rule 0057-F requires (requirements as of
    31 December 2025).
  - Molina: its site answers PAwatch's requests with an error page, and its robots.txt
    disallows the folder its PDFs are in.
  - Texas Medicaid fee-for-service: the state's PA requirements are spread through its provider
    manual's handbooks and an online fee lookup, with no list to read. Most Texas Medicaid
    members are in managed care, whose plans post lists (Blue Cross's is read).

## How a list becomes rows

1. **Read the page.** Every word comes from the PDF's text layer, where PDFium draws it (a
   workbook is read row by row the same way).
2. **Find the table.** A header that names a codes column ("CPT codes", "Codes", "Billing
   codes", "CPT® or HCPCS codes and/or how to obtain prior authorization") beside a service
   column sets the columns, even over three lines. A code is only read from the codes column,
   so the numbers around it (delegated group IDs, employer plan numbers, phone numbers, ZIP
   codes, ICD-10 exceptions) are never taken for codes. A codes title centred over codes that
   start further left moves the column to where they start.
3. **Find the rows.** In a ruled table, a row is the space between two rules that holds a
   service name; rules across the notes and codes columns separate a service's subgroups.
   Otherwise, a numbered item, or a service name level with its codes after a gap. Text between
   codes ("Arizona Pain Management Program") starts a new group. A page without a header carries
   the last one's columns when its codes line up under them.
4. **Read what each code needs.** Prior authorization, notification only, or site-of-service
   review; the vendor that manages it (eviCore, Carelon, Cohere, Evolent…); "not required for
   the following codes"; a date on the row ("effective February 1, 2027"). A statement heads the
   codes below it ("In addition, site of service will be reviewed ... for the following codes"),
   on the next page too when it ends a page. A footnote applies to the codes printed with its
   mark. What a row says once (its vendor, the requirement on its first line) reaches its codes
   on later pages, under "(cont.)".
5. **Read a code table.** A list that prints one code per row (Cigna's, Blue Cross's) is read
   row by row between its rules, with the row's dates: precertification from, removed from, a
   later date for Individual & Family plans, and the plans marked X. Each column starts where its
   text starts, also when titles and text are centred. A date cell may be in words: "Added
   1/1/2026" is a start, "effective since before 9/1/2019" isn't. An Updates column adds
   ("Add effective 7/1/2026") or removes a code from a date. Rows printed with the code on
   their last line are read from the bottom up, and a highlight colour means what the title
   page says ("Green highlighted codes are managed by EviCore"). A list that dates its rows is
   also the list as of each date it gives, so a removal scheduled for 29 December is an
   upcoming change today.
6. **Score.** Each row starts at 1.0 and loses confidence for named reasons (a code inside a
   sentence, a row with no service name, a code listed as both required and not, a start date
   more than six months after the list's own date); rows under 0.75 wait for review. (Blue
   Cross's January list dates four codes 1/1/2027 to 1/1/2030; its own summary says 1/1/2026.)
7. **Compare versions.** Codes added and removed, requirements and vendors that move; a code
   inside a range the other version prints isn't a change. Lists posted ahead of their date
   give upcoming changes.

## The service

- **Every morning:** download new versions politely (robots.txt, read as RFC 9309 reads it, so
  the longest matching rule wins; one request per second per host; a User-Agent that names the
  project), keep every file by content, read only what's new, compare, and email each customer
  the changes to their codes, once.
- **No false alerts from a misread list:** each new file is checked against the last version
  customers saw. One that reads no codes, has more than 2% of its rows in doubt, or changes
  more than 30% of the list with no dates printed that explain it is held until checked by eye.
  Replayed over the 29 versions read so far, it holds 2, both real mass removals (Blue Cross
  Medicaid on 1 April, UnitedHealthcare commercial on 1 November). Every run is on `/status`.
- **The web app:** look up any code across every plan, now and in the next list; a watchlist of
  your codes and ranges, the changes to them (upcoming first), a CSV export. Sign-in is an
  emailed link that works once for 15 minutes; no passwords.
- **The API** (`/v1/codes/{code}`, `/v1/changes`, `/v1/lists`), with a key per customer, of
  which only a hash is kept.
- **Plans:** Free (5 codes), Practice ($99 a month, 500 codes, the API), Agency ($299 a month,
  for billing companies). Stripe Payment Links; a signed webhook sets the plan.
- **No PHI:** PAwatch handles public payer documents and the codes a customer chooses, never
  patient data.

[`docs/DEPLOY.md`](docs/DEPLOY.md) sets it up on Render, Neon, Resend and Stripe.

## Quickstart

```bash
git clone https://github.com/faizanreza-cs/PAwatch && cd PAwatch
make setup
pawatch sync                                      # download the example lists and build
pawatch serve                                     # http://127.0.0.1:8000
pawatch extract path/to/list.pdf --out rows.csv   # one list into rows
pawatch inspect path/to/list.pdf --pages 5-6      # how each line is split into columns
pawatch audit path/to/list.pdf --n 60             # accepted rows beside their source line
pawatch changes old.pdf new.pdf                   # what changed between two versions
make eval                                         # the synthetic corpus and its scores
```

## Tests

**41 offline tests:** codes and ranges, tables built by hand from the real layouts and their
traps, effective dates, scoring, change detection and dated rows, robots.txt rules, the
downloader against a fake payer site,
the build into a database, and the web app end to end (sign-in links that work once, forms
that need their token, plan limits, API keys, the Stripe webhook's signature and replays,
digests sent once).

**Synthetic corpus** (`make eval`): five fictional plans in five layouts, two versions each,
with an answer key and the traps real lists contain. Every code is read with the right
requirement, no trap number is read as a code, and every change is found. The corpus was
written alongside the reader, so it is a regression check; accuracy on real lists is measured
by the audits above.

## Codes and CPT

CPT® is a registered trademark of the American Medical Association. PAwatch reads codes as
payers publish them and stores no CPT descriptors; rows carry the payer's own service name and
a link to the page. Cigna's and Blue Cross's lists print each code's CPT description: PAwatch
keeps none of them (nor revenue code names), and shows those rows as "Listed by code" with the
page; HCPCS Level II descriptions, which CMS publishes, are kept. The AMA licenses commercial
use of the CPT code set.

## License

Apache License 2.0 ([`LICENSE`](LICENSE), [`NOTICE`](NOTICE)). Payer lists are public documents;
this project isn't affiliated with any payer, and nothing it shows is coverage advice: check the
payer's own document.
