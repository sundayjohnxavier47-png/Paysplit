# PaySplit: Tool Choice Writeup

This document lists the tools, sandboxes, platforms, languages and frameworks used in PaySplit, and why I chose each one.

## Summary

| Area | Choice | Main reason |
|---|---|---|
| Language | Python 3.12 | I know it, and it has strong libraries for web apps, databases and HTTP APIs |
| Web framework | Flask 3.1 | Small and clear, so I can see how a request becomes a response |
| Templates and styling | Jinja2, plain CSS, a little JavaScript | Fast, simple, no build step, easy to host |
| Database (local) | SQLite | Zero setup |
| Database (live) | PostgreSQL on Render | Data survives restarts and redeploys |
| ORM | SQLAlchemy 2 (Flask-SQLAlchemy) | One set of Python models works on both databases |
| Payments sandbox | HePaid test mode | Nigerian virtual accounts, transfers, name enquiry and signed webhooks |
| KYC sandbox | Dojah sandbox | BVN/NIN lookup and a liveness/selfie widget |
| Email | ZeptoMail SMTP | Simple SMTP, no extra SDK, sender on a verified domain |
| Notifications | In-app table + ZeptoMail | One in-app copy, email as a best-effort second channel |
| Scheduling | APScheduler + GitHub Actions | Hourly in-app check plus a free daily wake-up job |
| Security | Flask-WTF (CSRF), Werkzeug hashing, hashed one-time tokens | Standard, well-tested tools |
| Production server | gunicorn | Real server for the live site |
| Testing | pytest | Automated tests with fake providers only inside tests |
| Hosting | Render (free web service and free PostgreSQL) | Deploys from GitHub, no card needed |
| Version control | Git and GitHub | Required deliverable, free public repo |
| Editor and OS | VS Code on Windows | What I use daily |
| AI assistant | Claude | Mentor and pair-programmer |

## Languages

**Python 3.12.** I learned it in my course, it is easy to read, and its ecosystem covers everything this project needs: web apps, databases, scheduling and HTTP calls. Since I had one week, using a language I already knew meant I could spend time on design and safety instead of syntax.

**HTML and CSS** for the pages. **JavaScript** is used only in small places: the light/dark theme toggle and explaining the rule form. Everything important (validation, calculations, security) happens on the server.

## Frameworks and libraries

- **Flask 3.1.** I chose it because it is small and shows how a web app works: a route receives a request and returns a response. I considered Django, which includes more but is heavier to learn in a week, and FastAPI, which is designed for APIs while I needed server-rendered pages. Blueprints and an app factory keep the code organised as it grows.
- **Jinja2 templates and one CSS file.** No front-end framework, so there is no build step and nothing extra to break when hosting. Colours are CSS variables, which made dark mode a small change.
- **SQLAlchemy 2 with Flask-SQLAlchemy.** I describe tables as Python classes and the same code runs on SQLite and PostgreSQL. It also protects against SQL injection.
- **Flask-WTF.** Adds CSRF tokens to every form, so another website cannot make a logged-in user's browser submit actions.
- **Werkzeug password hashing.** Passwords are never stored, only a one-way hash.
- **APScheduler.** Runs the hourly "is anyone's pay day here?" check inside the app, without a separate service.
- **requests.** Calls HePaid and Dojah with timeouts, and the code sorts every outcome into "clearly refused" or "unknown".
- **python-dotenv.** Loads secrets from a local `.env` file that is kept out of Git.
- **gunicorn.** The production web server used on the host (Flask's built-in server is for development only).
- **psycopg2-binary.** The driver that lets Python talk to PostgreSQL.
- **pytest.** Automated tests, with fake providers so tests never touch the internet.

## Database

**SQLite** locally needs no installation, which made development and testing quick. **PostgreSQL** online, because the free host wipes its own files on every restart and redeploy, so a file-based database would lose all data.

Three data choices matter for a money app:
- **Money is stored as integers in kobo**, never as decimals or floats, to avoid rounding errors. (BigInteger columns are used so large amounts do not overflow PostgreSQL's normal integer.)
- **Double-entry ledger.** Every movement is a debit in one account and an equal credit in another. The database refuses an unbalanced transaction, and entries are append-only. Balances are calculated from entries, never stored and changed by hand.
- **Unique constraints** on (user, rule, month) and on (user, month) make it impossible for the database to record the same rule or the same month twice. A unique provider event id makes webhook retries safe.

## Payments sandbox: HePaid test mode

HePaid is a payment layer built for Nigeria. Its test mode provides:
- **Dedicated virtual accounts** (collection accounts), which need a BVN or NIN.
- **Transfers** to Nigerian bank accounts, with an `Idempotency-Key` on every write.
- **Name enquiry** (`/banks/resolve`) before a beneficiary is saved.
- **Signed webhooks** with retries, so a pay-in or transfer outcome can be confirmed.

Every response uses the `{success, data, error}` envelope, and amounts are integer minor units (kobo). Test keys (`hp_test_sk_...`) create only test data. Production and staging endpoints were not deployed when I built this, so the test sandbox is the only environment used. No real money moves.

I chose HePaid over Paystack and Flutterwave because it provides virtual collection accounts and transfers in one sandbox, and its documented idempotency and webhook behaviour matched the safety design I wanted. Paystack's starter account refused third-party payouts; Flutterwave would also work but needed a different account setup.

## KYC sandbox: Dojah

Dojah is used for Nigerian BVN/NIN lookup and its liveness/selfie widget. The adapter normalises Dojah's answer into our own statuses: pending, in_review, approved, rejected. Full BVN/NIN numbers are passed to Dojah/HePaid and are **not stored** in our database; we keep only the identity type, the last four digits and the status. A user cannot create a collection account or disburse money until KYC is approved.

## Email

Transactional email now goes through **Brevo** (formerly Sendinblue) over its HTTPS API. My first deployment attempted SMTP with `smtplib`; the Render log showed a socket `TimeoutError` on port 587, because Render blocks outbound SMTP (25/465/587). Rather than guess at a password problem, I switched to an HTTPS API on port 443.

Brevo was chosen for the free transactional tier, a single-request JSON API, per-message delivery logs, and no extra SDK — it is one `requests` call with an `api-key` header. The app sends verification links, password-reset links and every notification through one `send(to, subject, body)` interface. Transport selection is automatic: Brevo if `BREVO_API_KEY` is set, then ZeptoMail's HTTPS API, then SMTP for local development. The key is read only from the environment, and errors report the HTTP status and Brevo's short error code, never the key or message body.

Two notes on scope: the app verifies email with one-time links (not OTP codes), so those are the emails wired here — no authentication flow was redesigned. And a `scripts/email_check.py` helper sends one real test message through the same mailer, so delivery can be confirmed end to end.

## Scheduling

**APScheduler** runs an hourly check inside the app, and a first check runs when the app wakes up, so a missed pay day is caught up. There is also a terminal command (`flask --app app run-due-splits`) and token-protected URLs for a daily job. A free **GitHub Actions** workflow calls those URLs once a day, which also wakes the sleeping Render service. I did not use a separate worker service because the free host does not offer one. The trade-off: the hourly check pauses while the free host sleeps, which is documented as a limitation.

## Hosting platform

**Render**, with a free web service and a free PostgreSQL database in the same region. I chose it because it deploys directly from GitHub, runs a normal long-lived Python process (which the scheduler needs), and needs no payment card. I did not choose serverless platforms because the app needs a background timer and a normal database. Trade-offs, both documented: the free web service sleeps when idle (about a minute to wake), and the free database expires 30 days after creation.

## Security tools and choices

Hashed passwords, CSRF tokens, hardened cookies (HttpOnly, SameSite, Secure in production), security headers, per-user access checks on every wallet, beneficiary, rule, disbursement and export, password re-entry before a manual split, a secret token on the daily-job URLs, server-side re-validation of every amount, rate limiting on sign-in and sign-up, and all secrets in environment variables kept out of Git. A "refuse to start without a real SECRET_KEY in production" check prevents accidentally running with a public development key. Webhook signatures are checked with HMAC-SHA256 in constant time, with a five-minute timestamp window. Verification and reset links are random tokens stored only as SHA-256 hashes. Audit rows never contain a BVN, NIN, selfie, token or secret.

## Development tools

- **Windows, VS Code, Git and GitHub:** the code is written, versioned and stored publicly on GitHub.
- **pytest** and a **setup-check script** (`check_setup.py`) catch missing files, packages, tables and environment variable names.
- **A reset script** (`reset_db.py`) recreates the database, and a **demo seed script** (`seed_demo.py`) creates a ready-to-use account.
- **A manual sandbox script** (`scripts/sandbox_check.py`) checks the real HePaid and Dojah keys, lists banks and balances, and optionally tests liveness and a BVN/NIN selfie match.
- **`docs/PROGRESS.md`** records each phase and the key design decision in plain English; **`docs/DEMO.md`** is the 3–5 minute demo script.
- **Claude (AI assistant):** used as a mentor and pair-programmer for planning, code, reviews and debugging. I am working through each file so that I can explain every part of the project.

## What I deliberately did not build

The brief allowed these cuts, and they are listed in the README under "Known limitations":

- PDF statements (HTML receipts and CSV statements are included instead).
- A full admin console (reconciliation is a CLI command and a token-protected URL).
- MFA and an OpenAPI document.
- A pixel-for-pixel export of the Figma file. The UI is rebuilt against the supplied screens and design system instead.
- A Dojah hosted-flow webhook; KYC uses the synchronous sandbox endpoints.

## Decisions I would revisit with more time

- Add database migrations (Alembic) instead of recreating the database.
- Add MFA and an idle-session timeout.
- Add a self-serve account-deletion flow (blocked by the append-only ledger rule).
- Add a full admin console for reconciliation and provider health.
- Add PDF statements in addition to CSV.
- Move webhook processing to a queue/worker so slow provider calls happen after the 2xx response.
- Handle provider fees in the ledger for every transfer outcome.
