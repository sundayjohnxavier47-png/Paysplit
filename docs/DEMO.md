# PaySplit demo script (3–5 minutes)

## Before recording

- Run `python reset_db.py --yes` so the database is clean.
- Confirm `.env` has the HePaid, Dojah and SMTP values. Never show `.env` on
  screen.
- Confirm the HePaid test webhook points to
  `https://paysplit-afaj.onrender.com/webhooks/hepaid` and is in **Test** mode.
- Have a clear selfie image ready.
- Open the HePaid test console in a second tab so you can trigger the pay-in.
- Keep the app at 100% zoom and use a clean browser profile.

Sandbox values:

- BVN: `22222222222`
- NIN: `70123456789`
- Do not use real identity numbers.

## 0:00 — What it is

Say: “PaySplit is a Flask app that splits a salary automatically. Salary lands
in a dedicated HePaid collection account, then PaySplit pays savings wallets and
bank beneficiaries in a priority order, and records every kobo in a
double-entry ledger. Everything is in provider sandbox mode, so no real money
moves.”

Show the home page briefly.

## 0:20 — Sign up and verify email

1. Sign up with a test address.
2. Open the inbox and click the verification link.
3. Point out: unverified users can log in but cannot open the dashboard.

## 1:00 — KYC and collection account

1. Open **Identity verification**.
2. Choose BVN, enter `22222222222`, upload the selfie.
3. Show the approved status.
4. Open **Collection account**, enter the BVN again, and create the account.
5. Point out: the BVN and selfie are sent to Dojah/HePaid and never stored; only
   the type, last four digits and decision remain.

## 1:40 — Wallets, beneficiary and rules

1. Create two savings wallets: “Rent” and “Emergency”.
2. Add a bank beneficiary. Show the HePaid name enquiry result before it is
   saved.
3. Add rules with different priorities, for example:
   - Priority 10: Rent, 10% of salary
   - Priority 20: Mother, fixed ₦10,000
   - Priority 30: Emergency, fixed ₦5,000
4. Pause and reactivate one rule to show the state change.

## 2:20 — Trigger the salary pay-in

In the HePaid test console, simulate a credit into the collection account (or
send a test bank transfer if the console provides one).

Then show:

- the new collection balance,
- the split run in History,
- the priorities being paid in order,
- the unallocated remainder staying in the collection account.

Say: “The webhook is signature-checked. The event id is stored once, so retries
cannot run the split twice. A pending row is saved before any transfer is sent.”

## 3:10 — History, receipt and statement

1. Open **History**.
2. Filter by status and destination.
3. Open a payment and show the ledger entries: each debit has an equal credit.
4. Open the receipt and use the print/save-as-PDF button.
5. Download the CSV statement.
6. Click **Export my data** to show the JSON export.

## 3:40 — Notifications and security

1. Open **Notifications** and show the login/KYC/split messages.
2. Mention audit logging for logins, KYC, rule changes and disbursements.
3. Mention hashed passwords, CSRF tokens, secure cookies, security headers,
   password re-entry before a manual split, per-user access checks and auth rate
   limiting.

## 4:10 — Architecture

Say: “The split engine, ledger and scheduler only import small provider ports.
HePaid and Dojah sit behind those ports, so a provider can be swapped without
touching the money logic. The ledger is double-entry and append-only; balances
are derived, never stored.”

## 4:40 — Limitations and close

Say: “I cut PDF statements, a full admin console, MFA and OpenAPI docs to keep
the core correct. I documented those cuts in the README. The result is a working
sandbox app with real provider integrations, a tested split engine and a
ledger that cannot go out of balance.”

## If the pay-in simulation is unavailable

Do not fake it in the demo. Show the collection account and explain that the
webhook is ready, then use **Run now** only if the collection account has real
test funds. The README lists this as a known limitation.
