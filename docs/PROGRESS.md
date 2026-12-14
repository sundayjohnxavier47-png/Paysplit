# PaySplit progress

## Phase 1 — data model, double-entry ledger, provider seam (done)

Built:

- New tables: users, wallets, beneficiaries, rules, KYC records, collection
  accounts, pay-ins, split runs, disbursements, ledger accounts/transactions/
  entries, webhook events, notifications, audit log, email tokens.
- Priority rules with a database check that each rule has exactly one
  destination and a unique constraint that each wallet/beneficiary has one rule.
- `services/ledger.py`: balanced double-entry postings, derived balances, and
  database-level protection against changing or deleting an entry.
- `services/ports.py`: `PaymentProvider` and `VerificationProvider` interfaces.
- `services/providers/hepaid.py`: real HePaid adapter with Bearer auth,
  Idempotency-Key on every write, `{success,data,error}` parsing, status
  normalisation, and HMAC-SHA256 webhook signature checking.
- Setup screens for saving wallets, verifying bank beneficiaries with HePaid
  name enquiry, and creating/editing/pausing/deleting priority rules.
- `reset_db.py`, updated `seed_demo.py`, `check_setup.py`, `.env.example`.
- Paystack and simulation code/tests removed.

Tests: 61 passing for Phase 1.

## Phase 2 — allocation, execution, webhooks, reconciliation (done)

Built:

- `services/allocation.py`: priority order, fixed/percent rules, floor
  rounding, remainder stays in collection, partial then skipped when the money
  runs out.
- `services/execution.py`: one split run per user/month, one payment row per
  rule/month, pending-first rows, retries only for clear failures, no automatic
  retry when the outcome is unknown, provider fees recorded in the ledger.
- `services/webhooks.py` and `/webhooks/hepaid`: signature-checked HePaid
  webhook, stored event ids, duplicate handling, pay-in verification before
  crediting, transfer status updates.
- `services/scheduler.py`, `/internal/run-due-splits`, `/internal/reconcile`,
  `flask run-due-splits`, `flask reconcile`, and the manual "Run now" button
  with password re-entry.
- `services/reconciliation.py`: resolves pending transfers from the provider,
  refreshes collection accounts and reports mismatches.

Tests: 92 passing.

Next:

- Phase 3: Dojah KYC (BVN/NIN + liveness), collection-account creation gated by
  approved KYC, email verification before the dashboard, password reset.

### Key design decision in plain English

1. The allocation engine is pure arithmetic: rules in, decisions out. It does
   not touch the database or a provider, so it is easy to test.
2. The payment row is saved as `pending` before any provider call. A crash can
   therefore never lead to a second payment.
3. A unique `(user, rule, month)` row is the final guard against paying the
   same rule twice, whatever triggered the run.
4. A clear provider refusal is retried with a new attempt reference. An
   unknown outcome stays pending and is only resolved by a webhook or the
   reconciliation check.
5. Percentages round down to whole kobo; the remainder stays in the collection
   account and is never silently moved.

## Phase 3 — KYC, collection account, email verification, password reset (done)

Built:

- `services/providers/dojah.py`: Dojah sandbox adapter. It runs a liveness
  check and a BVN/NIN selfie match, using Dojah's raw secret key and `AppId`
  headers. Statuses are normalised to approved/rejected.
- KYC page: BVN or NIN plus a selfie upload. Only the type, last four digits,
  provider reference and decision are stored; the number and image are
  discarded after the provider call.
- Collection-account page: requires approved KYC, asks for the BVN/NIN again,
  and calls HePaid's virtual-account endpoint. The number is not stored.
- `services/mailer.py` (ZeptoMail SMTP), `services/tokens.py` (hashed one-time
  links), and `services/rate_limit.py`.
- Email verification before the dashboard, resend verification, forgot
  password and reset password.
- Tests for the Dojah adapter, KYC gating, no-ID-storage, collection account,
  verification links, password reset and login rate limiting.

Tests: 117 passing.

Next:

- Phase 4: in-app and email notifications, receipts, CSV statements,
  filterable/paginated history, audit log and user data export.

### Key design decision in plain English

1. KYC and the collection account are two separate steps so the full BVN/NIN
   never has to be stored: it is used once for verification and once for the
   bank account, then forgotten.
2. Dojah's synchronous sandbox calls return an approved/rejected decision, so
   the app does not need to poll or fake a webhook.
3. One-time links are random tokens; only their SHA-256 hash is stored, so a
   database leak cannot be used to reset an account.
4. Unverified users can log in but cannot open the dashboard or move money.
5. Auth endpoints have a simple in-process rate limit, which is enough for the
   single-worker deployment.

## Phase 4 — notifications, history, receipts, statements, audit, export (done)

Built:

- `services/notifications.py`: every notification is written in-app first, then
  emailed if the user is verified. A dedupe key stops the same split or transfer
  creating duplicate messages.
- Notifications for new login, KYC decisions, split results, insufficient
  funds, failed/retrying transfers and an upcoming pay day.
- `services/audit.py`: audit rows for logins, KYC, collection accounts,
  wallet/beneficiary/rule changes, plan changes and manual splits. Sensitive
  numbers are never put in the detail.
- Filterable, paginated history with transaction detail, HTML receipts,
  CSV statements and a JSON export of the user's own data.
- Notifications page with unread badge and mark-all-read.
- Tests for notifications, audit, filters, pagination, CSV, export, receipts
  and per-user access control.

Tests: 135 passing.

Next:

- Phase 5: deploy to Render, configure provider webhooks, run the real HePaid
  and Dojah sandboxes end to end, rewrite README, finalise TOOL_CHOICES and
  write the demo script.

### Key design decision in plain English

1. A notification is always saved in-app first, so a broken SMTP server never
   loses the message.
2. A dedupe key makes notification creation idempotent, just like the ledger
   references and provider event ids.
3. Audit rows record who did what, when and from which IP, but never the BVN,
   NIN, selfie, token or secret.
4. History reads from disbursements, while the ledger remains the source of
   truth for money; the detail page shows both.
5. Exports contain only the logged-in user's own records and never the password
   hash or anyone else's data.

## Phase 5 — documentation and deployment tooling (done)

Built:

- Full README: architecture, what is real, local setup, environment variable
  names, provider setup, Render deployment, tests, exports and known
  limitations.
- `docs/DEMO.md`: a 3–5 minute demo script.
- `scripts/sandbox_check.py`: a manual check of the real HePaid and Dojah
  sandboxes, including optional liveness/selfie verification.
- `Procfile` with the gunicorn start command.
- `.github/workflows/daily.yml`: a free daily job that calls the token-protected
  run-due-splits and reconcile URLs, and wakes the free Render service.
- Local demo seed now creates an email-verified demo user so the UI can be
  shown without an inbox.

Tests: 135 passing.

Remaining after code:

- Set the provider and SMTP values in Render.
- Point the HePaid test webhook at the Render URL.
- Run the real sandbox check and trigger one test pay-in.

### Key design decision in plain English

1. The app is provider-agnostic: HePaid and Dojah sit behind ports.
2. Sandbox credentials are never committed; `.env` is ignored and `.env.example`
   lists names only.
3. The README separates what is real from what is sandbox, so the demo makes no
   false claims.
4. The demo script shows the ledger and idempotency, not just the happy path.
5. The daily GitHub Action is a free way to wake the sleeping host and run
   catch-up jobs.





### Key design decision in plain English

1. Money is stored as whole kobo, never a decimal, so rounding cannot create
   or destroy money.
2. Every movement is written twice: a debit in one account and an equal credit
   in another. The database refuses an unbalanced transaction.
3. Balances are not stored; they are added up from the ledger entries each
   time. That makes it impossible for a balance to drift away from history.
4. Ledger entries are append-only: the app refuses to update or delete them.
5. The split engine will only know the provider through a small interface, so
   replacing HePaid does not touch the ledger or the rules code.

## Phase 6 — settings, reversals, mode guard (done)

Built:

- `/settings`: salary plan, profile name and an in-app password change, with
  the plan form moved off the dashboard. The brief lists "settings" as a
  primary screen; it now exists in the nav.
- `transfer.reversed` is its own ledger movement. A success that comes back
  debits the collection account and credits the beneficiary payout, so the
  books stop claiming a paid beneficiary. A duplicate reversal is a no-op, a
  reversal of a row that never paid does nothing, and a reversed row is never
  retried in the same cycle (so a returned payment cannot be paid twice).
- Reconciliation now re-checks `success` rows for a later reversal.
- Webhooks whose `mode` does not match the key's mode (`Test` vs `Live`) are
  stored and ignored instead of acted on.
- History filter and badge support the `reversed` status.

Tests: 149 passing.

Next:

- Phase 7: fix `transfer.reversed` webhooks that arrive without a `status`
  field (the event type is now authoritative), and bring the documentation's
  test counts up to date.

### Key design decision in plain English

1. A webhook's **event type** is the provider's own classification, so it wins
   over a `status` field inside the payload. Trusting the field alone would
   silently drop a reversal that omits it, leaving a paid row that is never
   undone.

## Phase 7 — reversal signal, docs (done)

Built:

- `services/webhooks.py`: `transfer.reversed`, `transfer.succeeded` and
  `transfer.failed` now take their status from the event type, falling back to
  the payload's `status` only for other event types. A reversal with no status
  field is applied instead of being treated as `pending` and dropped.
- A regression test proves a reversal event without a status field still posts
  to the ledger.
- Documentation test counts corrected to the real total.
- The Content-Security-Policy now allows scripts only by per-request nonce
  instead of `'unsafe-inline'`. The three `onsubmit` confirms became a
  `data-confirm` attribute wired by a nonce'd script in `base.html`.
- An upload over `MAX_CONTENT_LENGTH` flashes a readable message and returns to
  the KYC page; a provider webhook body over the limit gets a plain 413 so the
  caller knows to retry.

Tests: 157 passing.

## Phase 8 — Figma-matched interface (done)

Built:

- A new design system in `static/style.css`: soft blue-grey canvas, white cards
  with a 16px radius, a 2E90FA blue primary, pill badges and chips, and a
  matching dark theme.
- Shared shell in `base.html`: white top bar with icon actions, notification
  bell with unread count, theme toggle, and the Figma mobile bottom navigation
  (Home, History, Destination, Split Rules).
- Rebuilt every screen against the supplied Figma captures:
  - Auth: centred cards, "Welcome back!", grey inputs, full-width blue buttons,
    show/hide password.
  - Dashboard: dark greeting panel, four stat tiles, onboarding checklist,
    salary-partition donut, allocation segmented bar, rule list, wallet cards.
  - Destination: Wallet/Beneficiary tabs, wallet cards with progress bars.
  - Split Rules: destination-type tiles, fixed/percent segmented control,
    priority, activation.
  - History: search, destination chips, month-grouped activity rows, CSV export.
  - Details, receipt, KYC stepper, collection account, notifications, settings.
- New `templates/_icons.html` inline SVG icon macro (no external assets, so the
  Content-Security-Policy stays strict).
- History search (`?q=`) now filters by destination, reference or note.

Tests: 157 passing.

### Key design decision in plain English

1. The look is driven by one stylesheet with CSS variables, so colours, spacing
   and dark mode change in one place instead of across twenty templates.
2. Icons are inline SVG macros rather than an icon font or CDN, so nothing
   external loads and the CSP can keep blocking third-party scripts.
3. The Figma mobile bottom bar is shown only below 760px; desktop keeps the
   top navigation, so one template serves both.
4. Every screen keeps the same routes, forms, names and CSRF tokens as before,
   so the redesign cannot change how money moves.
5. The donut, bars and cash-flow chart are plain HTML/CSS/SVG, with no chart
   library and no new dependency.

## Phase 9 — email over HTTPS (done)

Built:

- `services/mailer.py` now has two transports with the same interface:
  `SmtpMailer` (local development) and `ZeptoMailApiMailer` (the HTTPS API).
- `app.py` chooses the API transport automatically when
  `ZEPTOMAIL_API_TOKEN` is set, so production never opens an SMTP socket.
- `config.py`, `.env.example`, `check_setup.py`, README and the tool write-up
  updated. Four new tests cover the API payload, headers, refusals and network
  failures.

Why: the first deploy logged `TimeoutError` when connecting to
`smtp.zeptomail.com:587`. Render blocks outbound SMTP ports, so the provider was
fine and the network was not. Switching to the provider's HTTPS API fixed email
without changing any caller.

Tests: 161 passing.

## Phase 10 — Brevo transactional email (done)

Built:

- `services/mailer.py`: added `BrevoMailer`, a small HTTPS adapter for
  `POST https://api.brevo.com/v3/smtp/email` using the `api-key` header.
  Errors carry the HTTP status and Brevo's short error code only; the key and
  response body are never logged.
- `app.py`: transport priority is now Brevo → ZeptoMail HTTPS → SMTP. Nothing
  else in the app knows which one is active.
- `scripts/email_check.py`: sends one real test email through the same mailer,
  without printing secrets.
- `config.py`, `.env.example`, `check_setup.py`, README and the tool write-up
  updated. Five new tests cover the request shape, missing key, provider
  refusal, network failure, and a non-JSON error body.

No authentication, database or routing logic changed. Verification and
password-reset emails already share the single `mailer` extension, so they now
use Brevo automatically (the app uses one-time links, not OTP codes).

Tests: 166 passing.

## Phase 11 — hybrid real/demo mode, non-blocking email (done)

Built:

- Email verification no longer gates login or the dashboard. Unverified users
  see a reminder bar and can keep using the product; the verification link still
  works.
- `DEMO_PAYMENTS` / `DEMO_KYC` choose per area between the real sandbox and a
  clearly labelled demo. `auto` uses the real provider only when credentials
  exist.
- `services/providers/demo.py`: `DemoPaymentProvider` and
  `DemoVerificationProvider` implement the existing ports, never call a
  provider, and prefix everything `demo_`.
- Demo salary pay-in route, a "simulate a failed transfer" option, and demo
  collection accounts. Split execution, ledger, duplicate guards and statuses
  are the same code as the real path.
- Every page shows a DEMO MODE or REAL SANDBOX MODE banner. Demo KYC, accounts,
  salary and transfers are visibly labelled DEMO.
- `seed_demo.py` now creates a complete demo account (KYC, account, simulated
  salary, wallets, rules).
- Brevo was removed after the assessment brief confirmed ZeptoMail; SMTP is the
  configured transport, with ZeptoMail's HTTPS API as the Render workaround.
- README and TOOL_CHOICES now separate real integrations from simulation.

Tests: 167 passing, including the full demo journey, duplicate guard and a
simulated failed transfer.

## Phase 12 — in-app guide and income prompt (done)

Built:

- `/guide` page with the eight setup steps, each linking to the real screen,
  plus a legend for REAL SANDBOX / DEMO labels.
- A **Guide** link in the header and a Guide button on the dashboard.
- If a user has no expected income, the dashboard and the rule form now explain
  that rules need a salary plan and link straight to Settings, instead of a bare
  validation error.
- Four tests cover the guide, login requirement and both prompts.

Tests: 171 passing (targeted suite re-run; no money logic changed).

## Phase 13 — empty runs no longer lock the month (done)

Built:

- `execute_split` refuses to run when there are no active rules, so a no-op run
  is never created.
- A completed run whose payments all have status `skipped` (nothing moved) is
  reopened: its skipped rows are deleted (they have no ledger postings) and the
  run continues. An empty completed run is handled the same way.
- The scheduler skips users with no active rules.
- Tests: refused no-rule run, paused rule, empty completed run, and an
  all-skipped completed run.

Tests: 176 passing (targeted suite re-run; ledger logic unchanged).

### Key design decision in plain English

A month should only be "used up" when money actually moved. If a run produced
no successful, failed or pending payment, the user must be able to try again
once they add rules or receive salary.
