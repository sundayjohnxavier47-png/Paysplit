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
