# Running PAwatch as a service

Four free or cheap accounts, about an hour. Check each service's current prices when you sign
up.

| Piece | Service | Cost |
|---|---|---|
| Web app | Render (a Docker web service from this repo) | free tier sleeps when idle; Starter is about $7 a month |
| Database | Neon Postgres | free tier |
| Email | Resend | free tier |
| Payments | Stripe Payment Links | no monthly fee; Stripe's per-payment fee |
| Daily download, build and digest | GitHub Actions in a private repo | within the free minutes |

## 1. Database (Neon)

Create a project and copy its connection string (`postgresql://...`). It is
`PAWATCH_DATABASE_URL` everywhere below. The tables are created on first use.

## 2. The private ops repo

Create a private repo (e.g. `PAwatch-ops`) with:

- `sources/payers.yaml`: the full list of payer lists, in the format of
  [`sources/example.yaml`](../sources/example.yaml);
- `.github/workflows/daily.yml`: copy [`docs/ops/daily.yml`](ops/daily.yml) and set
  `PAWATCH_COMMIT` to the commit of this repo to run.

Add these repository secrets (Settings > Secrets and variables > Actions):
`PAWATCH_DATABASE_URL`, `PAWATCH_BASE_URL` (the app's address), `PAWATCH_EMAIL_FROM`,
`RESEND_API_KEY`, and `PAWATCH_OWNER_EMAIL` (you: told when a list fails or is held). Run the
workflow once by hand (Actions > Daily > Run workflow); it fills the database. The files of each
list's first run are its baseline, so audit a new list before its first run.

### When a run holds a file

Each new file is checked once, against the last version customers saw. One that reads no codes,
has more than 2% of its rows in doubt, or changes more than 30% of the list with no dates printed
that explain it, is held: stored, but nobody is alerted. You get an email. Check the file against
the payer's page (`pawatch inspect` and `pawatch audit` show how it was read), then:

```
pawatch holds                      # what is held, and why
pawatch release DOC_ID --note "checked 20 rows against the PDF"
```

It becomes a version, with its changes and alerts, at the next run. Every run, per list, is on
`https://<your app>/status`.

### Before moving `PAWATCH_COMMIT` to a newer engine

Re-read the archive with the new engine and compare with the last reading; any file that reads
differently is printed and the command fails:

```
pawatch check --archive data/archive --snapshot data/snapshot          # compare
pawatch check --archive data/archive --snapshot data/snapshot --save   # after reviewing
```

## 3. Email (Resend)

Add and verify your sending domain, create an API key (`RESEND_API_KEY`), and choose a sender
such as `PAwatch <alerts@yourdomain>` (`PAWATCH_EMAIL_FROM`). Until a domain is verified, Resend
only delivers to your own address.

## 4. Web app (Render)

Dashboard > New > Blueprint > this repo: [`render.yaml`](../render.yaml) creates the service
and a random `PAWATCH_SECRET`. Fill in `PAWATCH_DATABASE_URL`, `PAWATCH_BASE_URL` (the
`onrender.com` address, or your domain), `PAWATCH_EMAIL_FROM` and `RESEND_API_KEY`. Check
`https://<your app>/healthz`.

## 5. Payments (Stripe)

1. Products: "PAwatch Practice" ($99 a month) and "PAwatch Agency" ($299 a month).
2. A Payment Link for each. Their addresses are `STRIPE_LINK_PRACTICE` and
   `STRIPE_LINK_AGENCY`. The app adds the account id (`client_reference_id`) and the email.
3. Developers > Webhooks > add endpoint `https://<your app>/stripe/webhook`, events
   `checkout.session.completed` and `customer.subscription.deleted`. Its signing secret is
   `STRIPE_WEBHOOK_SECRET`.
4. Settings > Billing > Customer portal: turn it on and copy its link (`STRIPE_PORTAL_URL`).

Test the whole path in Stripe's test mode first: sign up, upgrade with test card 4242 4242 4242
4242, and check that the account page shows the new plan.

## Before charging

CPT® is a registered trademark of the American Medical Association, and the AMA licenses
commercial use of the CPT code set. PAwatch shows codes as payers publish them and no CPT
descriptors, but get an AMA distribution license, or legal advice, before you take payments.
