# PaySplit

PaySplit is a Flask salary-splitting app built for the Talent Nation assessment.
A salary lands in a dedicated collection account; PaySplit pays savings wallets
and bank beneficiaries in a priority order, and records every movement in an
immutable double-entry ledger.

- **Live app:** https://paysplit-afaj.onrender.com
- **Repository:** https://github.com/sundayjohnxavier47-png/Paysplit
- **Tool-choice writeup:** [TOOL_CHOICES.md](TOOL_CHOICES.md) — the tools, sandboxes, platforms and languages used, and why each was chosen.
- **Status:** all 176 automated tests pass
- **Money:** sandbox or clearly labelled demo only. No real money moves.

## Run modes (real sandbox vs demo)

Every page carries a banner saying which mode is active:

- **REAL SANDBOX MODE** — HePaid test payments and/or Dojah sandbox KYC.
- **DEMO MODE** — a clearly labelled simulation: salary, transfers and/or KYC
  are simulated, recorded as `DEMO`, and **not** claimed to be provider results.

Mode is chosen per area at startup:

| Variable | Values | Meaning |
|---|---|---|
| `DEMO_PAYMENTS` | `auto` (default) | Demo only when `HEPAID_SECRET_KEY` is missing |
| | `1` | Always use demo payments |
| | `0` | Always use HePaid |
| `DEMO_KYC` | `auto` (default) | Demo only when Dojah keys are missing |
| | `1` | Always use demo KYC |
| | `0` | Always use Dojah |

A demo KYC record is stored with a `demo_` provider reference and shown as
**DEMO verified**; demo collection accounts, salary pay-ins and transfers are
labelled **DEMO** in the UI and history. Demo money is written to the same
double-entry ledger, so balances and duplicate guards behave exactly like the
real path.

## What is real, and what is sandbox

| Area | Provider | What is real |
|---|---|---|
| Payments | HePaid test mode | Virtual collection accounts, bank name enquiry, transfers, signed webhooks, idempotency |
| Payments (fallback) | Built-in demo provider | Simulated salary, transfers and balances, labelled DEMO |
| KYC | Dojah sandbox | BVN/NIN lookup plus liveness/selfie match |
| KYC (fallback) | Built-in demo provider | Simulated decision, labelled DEMO verified |
| Email | ZeptoMail SMTP / HTTPS API | Verification, reset, notification email |
| Database | PostgreSQL on Render | Real persistence, reset with `reset_db.py` |

Fake providers used by the automated tests exist only inside `tests/`. The
application's demo provider lives in `services/providers/demo.py`, is selected
only when configured, and never contacts a provider.

## Architecture

```
app.py                  app factory, CSRF, security headers, scheduler, CLI
auth.py                 sign-up, login, email verification, password reset,
                        settings (plan, profile, password change)
dashboard.py            dashboard, manual split, history, receipts, exports
setup.py                wallets, beneficiaries, rules
kyc.py                  Dojah KYC and HePaid collection account
webhooks.py             signed HePaid webhook endpoint
services/
  ports.py              PaymentProvider / VerificationProvider interfaces
  providers/hepaid.py   real HePaid adapter
  providers/dojah.py    real Dojah adapter
  ledger.py             balanced postings and derived balances
  allocation.py         priority, fixed/percent, rounding, remainder
  execution.py          pending-first split execution
  webhooks.py           verify, store and process provider events
  reconciliation.py     compare our records with the provider
  scheduler.py          hourly pay-day check
  notifications.py      in-app + email messages
  audit.py              audit log for sensitive actions
  mailer.py             SMTP
  tokens.py             hashed one-time links
  rate_limit.py         auth endpoint limits
models.py               SQLAlchemy models
templates/              Jinja pages
static/style.css        light/dark styling
reset_db.py             destructive database reset
seed_demo.py            optional local demo account
check_setup.py          local setup checker (never prints secret values)
scripts/sandbox_check.py  manual real-sandbox check
```

The split engine, ledger and scheduler only import the provider **ports**. They
never import HePaid or Dojah directly, so a provider can be replaced without
touching the money logic.

## Money rules

- Money is always an integer number of **kobo**. No floats, ever.
- Every movement is a debit in one ledger account and an equal credit in
  another. The database refuses an unbalanced transaction.
- Balances are derived from ledger entries; they are never stored and mutated.
- Ledger entries are append-only.
- Percentages round down to whole kobo; the remainder stays in the collection
  account.
- One split run per user per month, one payment per rule per month.
- A run with no active rules is refused instead of creating an empty run. A
  completed run that moved nothing (empty, or every rule skipped for lack of
  money) is reopened, so a no-op can never lock the month.
- A payment row is saved as `pending` before any provider call.
- A clear provider refusal is retried with a new attempt reference. An unknown
  outcome is never auto-retried; a webhook or the reconciliation check resolves
  it.

## Run locally

Requires Python 3.12+.

```bash
python -m venv venv
# Git Bash on Windows:
source venv/Scripts/activate
# macOS/Linux:
# source venv/bin/activate

pip install -r requirements.txt
cp .env.example .env      # then fill in your own values
python reset_db.py --yes
flask --app app run --debug
```

Open http://127.0.0.1:5000.

Optional demo account:

```bash
python seed_demo.py
```

Check local setup without printing secrets:

```bash
python check_setup.py
```

## Environment variables

Never commit `.env`. Use `.env` locally and the Render dashboard in production.

```text
SECRET_KEY
DATABASE_URL
HEPAID_SECRET_KEY
HEPAID_BASE_URL
HEPAID_WEBHOOK_SECRET
DOJAH_APP_ID
DOJAH_PRIVATE_KEY
DOJAH_PUBLIC_KEY
DOJAH_BASE_URL
SMTP_HOST
SMTP_PORT
SMTP_USERNAME
SMTP_PASSWORD
SMTP_FROM
ZEPTOMAIL_API_TOKEN
ZEPTOMAIL_API_URL
DEMO_PAYMENTS
DEMO_KYC
CRON_TOKEN
PRODUCTION
SCHEDULER_ENABLED
```

Names only; no values belong in this README.

## Provider setup

### HePaid (payments sandbox)

1. Create a HePaid product and a **Test** secret key (`hp_test_sk_...`).
2. Put the key in `HEPAID_SECRET_KEY`. The test base URL is the default
   `HEPAID_BASE_URL`.
3. Add a test webhook endpoint:
   `https://paysplit-afaj.onrender.com/webhooks/hepaid`
4. Subscribe to `virtual_account.credited`, `transfer.succeeded`,
   `transfer.failed`, `transfer.reversed` and `ping`.
5. Put the `whsec_...` signing secret in `HEPAID_WEBHOOK_SECRET`.
6. Run `python scripts/sandbox_check.py` to verify the key and list banks.

### Dojah (KYC sandbox)

1. Create a Dojah sandbox account.
2. Put the App ID in `DOJAH_APP_ID` and the secret key in
   `DOJAH_PRIVATE_KEY`. Do not add a `Bearer` prefix; the adapter sends the key
   raw.
3. Documented sandbox values:
   - BVN: `22222222222`
   - NIN: `70123456789`
4. Use the app's KYC page with a clear selfie. The adapter calls Dojah liveness
   and the BVN/NIN selfie-match endpoint.

### Email (ZeptoMail)

The assessment supplies ZeptoMail SMTP credentials. The app uses that SMTP
account by default:

1. Set `SMTP_HOST=smtp.zeptomail.com`, `SMTP_PORT=587`,
   `SMTP_USERNAME=emailapikey`, `SMTP_PASSWORD` and `SMTP_FROM` (a verified
   sender on the `talentnation.ai` domain).
2. Port 587 uses STARTTLS with certificate validation before the password is
   sent; port 465 uses implicit TLS.
3. `ZEPTOMAIL_API_TOKEN` is optional. When set, the app uses ZeptoMail's HTTPS
   API instead of SMTP — same provider, different transport. This matters on
   Render, whose free tier blocks outbound SMTP ports (see Known limitations).
4. During development, send only to your own test addresses.

**Testing email**

```bash
python scripts/email_check.py you@example.com
```

The script uses the same mailer the web app uses and never prints the
credential. On the live site, use **Resend verification email** or **Forgot
password**.

## Tests

```bash
python -m pytest -q
```

176 tests cover allocation, ledger balance and immutability, idempotency,
no-double-payment, webhook signatures and duplicates, KYC gating, access
control, email verification, password reset, notifications, filters, CSV,
export, reconciliation and the labelled demo journey.

## Deploy to Render

- Build command: `pip install -r requirements.txt`
- Start command (also in `Procfile`):
  `gunicorn "app:create_app()" --workers 1 --threads 4 --timeout 120`
- Health check: `/health`
- Set the environment variables above in the Render dashboard. Set
  `PRODUCTION=1`.
- Use the Render PostgreSQL URL as `DATABASE_URL`.
- Add the HePaid webhook URL and signing secret.
- After the first deploy, open `/health` and run
  `python scripts/sandbox_check.py` locally.

### Daily job

`.github/workflows/daily.yml` calls the token-protected
`/internal/run-due-splits` and `/internal/reconcile` URLs once a day. Set the
repository variable `PAYSPLIT_URL` and the repository secret `CRON_TOKEN`.
This wakes the free Render service and catches up splits when the hourly
APScheduler is asleep.

## Data export and receipts

- Every payment has an HTML receipt at `/disbursements/<id>/receipt`.
- Statement CSV: `/statements.csv`, with history filters.
- Full account data export: `/export.json`.
- Filterable, paginated history: `/history`.

## Known limitations

These are deliberate cuts for the deadline:

- No PDF statements (HTML receipts + CSV instead).
- No full admin console; reconciliation is a CLI command and a token-protected
  URL.
- No MFA or OpenAPI document.
- The web UI follows the provided Figma design system: blue primary, soft
  blue-grey canvas, white rounded cards, a dark dashboard header, stat tiles,
  a salary-partition donut, month-grouped history with search and filter chips,
  and a mobile bottom navigation. It is a responsive implementation of the
  supplied screens, not a pixel-for-pixel export.
- Render's free web service sleeps when idle; the hourly scheduler pauses and
  catches up on wake. The daily GitHub Action helps.
- The split is one run per user per month. Extra pay-ins in the same month stay
  in the collection account until the next cycle.
- Provider fees are recorded when the provider reports them on a terminal
  transfer; they are not reserved before a transfer.
- Dojah KYC is synchronous. The app does not use a Dojah hosted-flow webhook.
- A `transfer.reversed` event is recorded and undone in the ledger, but the
  same cycle is not paid again automatically; a reversal is resolved by the
  user or the next cycle, so a returned payment can never be paid twice.
- Render's free tier blocks outbound SMTP ports (25/465/587). The deployed app
  therefore uses ZeptoMail's HTTPS API when `ZEPTOMAIL_API_TOKEN` is set; plain
  SMTP works locally. This is the only reason the API transport exists.
- In demo mode, salary, transfers and KYC are simulated and labelled. They are
  not provider results and must not be presented as such.
- The sandbox pay-in must be triggered from the HePaid console or a real
  sandbox bank transfer when payments are in real mode; HePaid does not document
  a public "simulate credit" endpoint. Demo mode has its own pay-in button.
- Email verification is a reminder, not a login gate; unverified users can use
  the product, and the header shows a prompt to verify.

## Demo walkthrough

There is also an in-app **Guide** page (`/guide`, linked in the header and on the
dashboard) that walks a user through the same steps. If a user tries to create a
rule before setting a salary plan, the app shows a "Set your salary plan first"
prompt with a direct link instead of a bare error.

1. Register, then log in (email verification does not block).
2. **Identity verification** → BVN `22222222222` + any clear image. In demo mode
   the result is labelled **DEMO verified**.
3. **Collection account** → confirm. In demo mode this is a **DEMO account**.
4. **Simulate salary pay-in** on the dashboard (demo mode).
5. Create a savings wallet and a bank beneficiary, then split rules (fixed and
   percentage).
6. **Run now** (enter your password) — or tick *Simulate a failed transfer* to
   show a failed status and the money returning to the collection account.
7. Open **History** → transaction detail → receipt. Every row is labelled DEMO
   where it applies and every movement is in the double-entry ledger.

`python seed_demo.py` creates a ready account (`demo@paysplit.test` /
`demo12345`) with demo KYC, a demo collection account, ₦600,000 simulated
salary, wallets and rules.

## Demo

See `docs/DEMO.md` for a 3–5 minute walkthrough.
