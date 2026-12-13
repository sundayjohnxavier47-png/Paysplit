# PaySplit

PaySplit is a Flask salary-splitting app built for the Talent Nation assessment.
A salary lands in a dedicated collection account; PaySplit pays savings wallets
and bank beneficiaries in a priority order, and records every movement in an
immutable double-entry ledger.

- **Live app:** https://paysplit-afaj.onrender.com
- **Repository:** https://github.com/sundayjohnxavier47-png/Paysplit
- **Status:** all 166 automated tests pass
- **Money:** test/sandbox only. No real money moves.

## What is real, and what is sandbox

| Area | Provider | What is real |
|---|---|---|
| Payments | HePaid test mode | Virtual collection accounts, bank name enquiry, transfers, signed webhooks, idempotency |
| KYC | Dojah sandbox | BVN/NIN lookup plus liveness/selfie match |
| Email | ZeptoMail SMTP | Verification, reset, notification email |
| Database | PostgreSQL on Render | Real persistence, reset with `reset_db.py` |

There is **no simulation mode** and no mock provider in the application. Fake
providers exist only inside `tests/`.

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
BREVO_API_KEY
BREVO_SENDER_EMAIL
BREVO_SENDER_NAME
BREVO_API_URL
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

### Email

Production uses **Brevo** (formerly Sendinblue) over its HTTPS API, because
Render blocks outbound SMTP ports (25/465/587). ZeptoMail's HTTPS API and plain
SMTP remain available as fallbacks; the app picks the first transport whose
credentials are set, in this order: Brevo, ZeptoMail, SMTP.

**Brevo setup**

1. Create a free Brevo account.
2. Add a sender: **Senders, Domains & IPs → Senders** → add the address you will
   send from (e.g. `no-reply@talentnation.ai`) and confirm it. If you own the
   domain, verifying the domain is better than verifying one address.
3. Create an API key: **SMTP & API → API Keys → Create a new API key**. It
   starts with `xkeysib-`. Give it transactional-email access only.
4. Set on the host:
   - `BREVO_API_KEY` — the key from step 3
   - `BREVO_SENDER_EMAIL` — the confirmed sender from step 2
   - `BREVO_SENDER_NAME` — optional, defaults to `PaySplit`

**Testing email**

```bash
# locally, with the Brevo values in .env
python scripts/email_check.py you@example.com
```

The script uses the same mailer the web app uses and never prints the key. On
the live site, use **Resend verification email** or **Forgot password** and
check the Brevo **Transactional → Logs** page for the delivery status.

**ZeptoMail / SMTP (fallback)**

1. In ZeptoMail, copy the **Send Mail Token** and set `ZEPTOMAIL_API_TOKEN`
   plus `SMTP_FROM` (a sender on the verified domain).
2. For local SMTP instead, set `SMTP_HOST=smtp.zeptomail.com`,
   `SMTP_PORT=587`, `SMTP_USERNAME=emailapikey` and `SMTP_PASSWORD`.
3. During development, send only to your own test addresses.

## Tests

```bash
python -m pytest -q
```

166 tests cover allocation, ledger balance and immutability, idempotency,
no-double-payment, webhook signatures and duplicates, KYC gating, access
control, email verification, password reset, notifications, filters, CSV,
export and reconciliation.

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
- The sandbox pay-in must be triggered from the HePaid console or a real
  sandbox bank transfer; HePaid does not document a public "simulate credit"
  endpoint.

## Demo

See `docs/DEMO.md` for a 3–5 minute walkthrough.
