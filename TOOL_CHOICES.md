# PaySplit: Tool Choice Writeup

This document lists the tools, sandboxes, platforms, languages and frameworks used in PaySplit, and why I chose each one.

## Summary

| Area | Choice | Main reason |
|---|---|---|
| Language | Python 3.12 | I know it, and it has strong libraries for web apps, databases and payments |
| Web framework | Flask 3.1 | Small and clear, so I can see how a request becomes a response |
| Templates and styling | Jinja2, plain CSS, a little JavaScript | Fast, simple, no build step, easy to host |
| Database (local) | SQLite | Zero setup |
| Database (live) | PostgreSQL on Render | Data survives restarts and redeploys |
| ORM | SQLAlchemy 2 (Flask-SQLAlchemy) | One set of Python models works on both databases |
| Payments sandbox | Paystack test mode (Transfers API) | Built for Nigeria, has a sandbox and a Transfers API |
| Payout fallback | Built-in simulation mode | Paystack blocks payouts for my starter account |
| Scheduling | APScheduler | Runs the pay-day check inside the app |
| Security | Flask-WTF (CSRF), Werkzeug hashing | Standard, well-tested tools |
| Production server | gunicorn | Real server for the live site |
| Testing | pytest | Automated tests with a fake payment provider |
| Hosting | Render (free web service and free PostgreSQL) | Deploys from GitHub, no card needed |
| Version control | Git and GitHub | Required deliverable, free public repo |
| Editor and OS | VS Code on Ubuntu Linux | What I use daily |
| AI assistant | Claude | Mentor and pair-programmer |

## Languages

**Python 3.12.** I learned it in my course, it is easy to read, and its ecosystem covers everything this project needs: web apps, databases, scheduling and payment calls. Since I had one week, using a language I already knew meant I could spend time on design and safety instead of syntax.

**HTML and CSS** for the pages. **JavaScript** is used only in two small places: the light/dark theme toggle and hiding the bank fields on the rule form when the money goes to savings. Everything important (validation, calculations, security) happens on the server.

## Frameworks and libraries

- **Flask 3.1.** I chose it because it is small and shows how a web app works: a route receives a request and returns a response. I considered Django, which includes more but is heavier to learn in a week, and FastAPI, which is designed for APIs while I needed server-rendered pages. Blueprints and an app factory keep the code organised as it grows.
- **Jinja2 templates and one CSS file.** No front-end framework, so there is no build step and nothing extra to break when hosting. Colours are CSS variables, which made dark mode a small change.
- **SQLAlchemy 2 with Flask-SQLAlchemy.** I describe tables as Python classes and the same code runs on SQLite and PostgreSQL. It also protects against SQL injection.
- **Flask-WTF.** Adds CSRF tokens to every form, so another website cannot make a logged-in user's browser submit actions.
- **Werkzeug password hashing.** Passwords are never stored, only a one-way hash.
- **APScheduler.** Runs the hourly "is anyone's pay day here?" check inside the app, without a separate service.
- **requests.** Calls the Paystack API with a timeout, and the code sorts every outcome into "clearly refused" or "unknown".
- **python-dotenv.** Loads secrets from a local `.env` file that is kept out of Git.
- **gunicorn.** The production web server used on the host (Flask's built-in server is for development only).
- **psycopg2-binary.** The driver that lets Python talk to PostgreSQL.
- **pytest.** Automated tests, with a fake Paystack so tests never touch the internet.

## Database

**SQLite** locally needs no installation, which made development and testing quick. **PostgreSQL** online, because the free host wipes its own files on every restart and redeploy, so a file-based database would lose all data.

Two data choices matter for a money app:
- **Money is stored as integers in kobo**, never as decimals or floats, to avoid rounding errors. (BigInteger columns are used so large amounts do not overflow PostgreSQL's normal integer.)
- **A unique constraint on (rule, month)** makes it impossible for the database to record the same rule being paid twice in one month.

## Payments and sandboxes

**Paystack test mode (sandbox).** I chose Paystack because it is built for Nigeria and offers a Transfers API with a test mode. Its documented flow (create a recipient, then send a transfer with a unique reference) matched the safety design I wanted. I used my own test key, kept in an environment variable.

**What happened.** Paystack accepted my test key and answered my requests, but refused payouts to other people with: *"You cannot initiate third party payouts as a starter business."* Payouts need an activated business account, which I do not have. My app recorded this correctly as a failed payment with Paystack's own message.

**Simulation mode (fallback).** To keep the live demo working, I added `PAYMENT_MODE=simulate`. Bank payments are recorded as completed with the note "Simulated: no real transfer was made", and nothing is sent anywhere. The real Paystack code stays in the project and is switched on by setting `PAYMENT_MODE=paystack`. I state this clearly in the README, the demo video and the history page so that nothing is presented as real that is not.

**Alternatives.** Flutterwave also offers a transfer sandbox with test bank accounts. I read its documentation as a fallback but did not build it, because it needs its own account setup and IP whitelisting, which does not suit a free host whose addresses change.

## Scheduling

**APScheduler** runs an hourly check inside the app, and a first check runs when the app wakes up, so a missed pay day is caught up. There is also a terminal command (`flask --app app run-due-splits`) and a protected URL for a daily job. I did not use a separate worker service because the free host does not offer one. The trade-off: the hourly check pauses while the free host sleeps, which is documented as a limitation.

## Hosting platform

**Render**, with a free web service and a free PostgreSQL database in the same region. I chose it because it deploys directly from GitHub, runs a normal long-lived Python process (which the scheduler needs), and needs no payment card. I did not choose serverless platforms because the app needs a background timer and a normal database. Trade-offs, both documented: the free web service sleeps when idle (about a minute to wake), and the free database expires 30 days after creation.

## Security tools and choices

Hashed passwords, CSRF tokens, hardened cookies (HttpOnly, SameSite, Secure in production), security headers, per-user access checks on every rule, password re-entry before a manual split, a secret token on the daily-job URL, server-side re-validation of every amount, and all secrets in environment variables kept out of Git. A "refuse to start without a real SECRET_KEY in production" check prevents accidentally running with a public development key.

## Development tools

- **Ubuntu Linux, VS Code, Git and GitHub:** the code is written, versioned and stored publicly on GitHub.
- **pytest** and a **setup-check script** (`check_setup.py`) catch missing files, packages and database columns.
- **A demo seed script** (`seed_demo.py`) recreates a ready-to-use demo account in one command, which matters because I work on shared computers and every fresh clone starts with an empty database.
- **Claude (AI assistant):** used as a mentor and pair-programmer for planning, code, reviews and debugging. I am working through each file so that I can explain every part of the project.

## Decisions I would revisit with more time

- Activate the Paystack account and confirm real transfers with webhooks.
- Detect incoming salary with open banking instead of a manual button.
- Add database migrations (Alembic), login rate limiting, email verification, password reset and an idle-session timeout.
- Add a daily GitHub Actions job so splits run even when the free host is asleep.
- Verify a recipient's account name with the provider before saving a rule.