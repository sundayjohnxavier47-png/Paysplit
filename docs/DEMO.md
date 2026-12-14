# PaySplit demo script (3–5 minutes)

This build has two clearly labelled run modes. Record in **DEMO MODE** so the
whole journey works even if a provider sandbox is slow; say plainly which parts
are simulated. The real HePaid/Dojah adapters stay in the code and are used when
their credentials are configured.

## Before recording

- Push the latest code and wait for the Render deploy.
- On Render, unless you have confirmed both sandboxes work today, set:
  - `DEMO_KYC=1`
  - `DEMO_PAYMENTS=1`
  These force the labelled demo mode. Remove them to return to real sandboxes.
- Open the live site at 100% zoom in a clean browser profile.
- Have a JPG/PNG image ready for the selfie field.
- Never show `.env` or any secret on screen.

## 0:00 — What it is

Say: “PaySplit is a Flask app that splits a salary automatically. Salary lands
in a collection account, PaySplit pays savings wallets and bank beneficiaries in
a priority order, and every kobo is recorded in a double-entry ledger. Today it
is running in DEMO MODE — simulated salary and demo KYC — so no real money moves.
The same code path talks to HePaid and Dojah when real sandbox credentials are
configured.”

Point at the banner: **DEMO MODE — simulated salary and/or demo KYC.**

## 0:20 — Register and log in

1. Create an account with a real email and a password.
2. You land on the dashboard immediately. Point out the email reminder bar:
   verification is a nudge, not a login gate.
3. Show the four stat tiles and the setup checklist.

## 0:50 — Demo KYC

1. Open **Identity verification** (or the checklist).
2. Note the notice: **DEMO KYC MODE — not a real Dojah verification.**
3. Choose BVN, enter `22222222222`, upload the selfie, submit.
4. Show the result: **approved** with a **DEMO verified** badge.
5. Say: “The real adapter calls Dojah liveness and the BVN/NIN selfie match;
   this demo path is labelled and never claims to be a provider result.”

## 1:20 — Collection account

1. Open **Collection account**, enter the same 11 digits, create it.
2. Show the **DEMO account** badge and the simulated account number.
3. Say: “In real mode this is a HePaid virtual account. The KYC gate is the same
   in both modes — no approved KYC and active account, no disbursement.”

## 1:40 — Wallets, beneficiary, rules

1. **Destination → Wallet**: create “Rent” with a target.
2. **Beneficiary** tab: add a beneficiary. In demo mode the name enquiry is
   simulated and returns a DEMO account name. In real mode this is a HePaid name
   enquiry before saving.
3. **Split Rules**: add two rules:
   - Rent, Percent, 10, priority 10
   - Mother, Fixed, ₦100,000, priority 20
4. Point out the destination-type tiles and the fixed/percent control.

## 2:20 — Simulated salary

1. On the dashboard, use **Simulate salary pay-in** with `600000.00`.
2. Show the collection balance update and the **DEMO salary received**
   notification.
3. Say: “In real mode a signed HePaid webhook confirms the credit, stores the
   transaction once, and triggers the split automatically.”

## 2:45 — Run the split

1. Enter your password and press **Run now**.
2. Show the flash summary: payments made, amount moved, any skips.
3. Press **Run now** again — show “already run”. Say: “One run per month, one
   payment per rule per month. A retry can never pay a beneficiary twice.”
4. Optionally tick **Simulate a failed transfer (DEMO)** and run in a fresh
   browser account, to show a failed status and the money returning to the
   collection account.

## 3:15 — History, detail, receipt

1. Open **History**: month-grouped rows, search, All/Wallets/Transfer chips,
   DEMO badges.
2. Open a payment → detail → ledger movements: every debit has an equal credit.
3. Open the receipt and use **Print / save as PDF** (browser print-to-PDF).
4. Download the CSV statement.

## 3:45 — Settings, notifications, security

1. **Settings**: salary plan, profile, password change, account status.
2. **Notifications**: login, KYC, split results, simulated failed transfer.
3. Mention: hashed passwords, CSRF, nonce-based CSP, secure cookies, per-user
   access checks, password re-entry before a manual split.

## 4:20 — Architecture and what is real

Say: “The split engine, ledger and scheduler only know small provider ports.
HePaid and Dojah sit behind those ports; the demo providers implement the same
ports, never make a network call, and prefix everything `demo_`. The ledger is
double-entry and append-only, balances are derived, and the database refuses an
unbalanced transaction.”

## 4:40 — Close

Say: “I prioritised a reliable, complete journey. Cuts: PDF statements, a full
admin console, MFA and pixel-perfect Figma matching. Email on Render needs
ZeptoMail’s HTTPS API because the free tier blocks SMTP. Everything is documented
in the README and TOOL_CHOICES.”
