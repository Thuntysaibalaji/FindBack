# FindBack — Campus Lost & Found

**A practical full-stack recovery platform that helps students reconnect with missing belongings.**

Lost-and-found notices often disappear in group chats. FindBack centralizes reports, compares potential matches using understandable scoring, and gives finders a private ownership-verification workflow.

## What works

- **Report and discover:** publish lost or found items, search by item or location, and filter by category or report type.
- **Explainable matching:** rank opposite-type reports by category, title/description overlap, location, and event-date proximity. Every result includes reasons, not just a score.
- **Ownership claims:** a signed-in user can submit private evidence for another person's found report; the finder approves or rejects it.
- **Recovery workflow:** approving a claim resolves its report and rejects competing pending claims atomically. Report owners can also close reports.
- **Persistent data:** SQLite stores accounts, reports, claims, and sessions across restarts.
- **Responsive dashboard:** desktop and mobile layouts, live report counters, search, and a personal workspace.
- **Privacy-conscious local prototype:** scrypt password hashes, hashed session tokens, HttpOnly/SameSite cookies, server-side authorization, parameterized SQL, and no public claim evidence.

## Run locally

Requires **Python 3.10+**. No third-party Python or JavaScript packages are needed.

```bash
git clone https://github.com/Thuntysaibalaji/FindBack.git
cd FindBack
python server.py --seed
```

Open **http://127.0.0.1:8000**. The optional `--seed` flag adds six fictional reports to an empty database for exploration. To try a real claim, create two separate accounts; publish a found report in one and claim it in the other. Sample reports cannot be claimed.

Start without the flag for a clean database. Override the database location with `--db path/to/file.db`.

## Architecture

```mermaid
flowchart LR
  A[Browser dashboard] -->|JSON HTTP API| B[Python HTTP server]
  B --> C[SQLite store]
  B --> D[Matching engine]
  D -->|Ranked results and reasons| B
  C --> E[Users / sessions / reports / claims]
```

| Layer | Technology |
|---|---|
| Frontend | Semantic HTML, responsive CSS, native JavaScript |
| Backend | Python standard library, threaded HTTP server |
| Database | SQLite with foreign keys and explicit claim transactions |
| Matching | Token-set Jaccard similarity, category and date constraints |
| Quality | Python unittest, syntax checks, GitHub Actions workflow |

### Matching approach

The candidate must have the same category, opposite report type, be open, and have a found date between 0 and 30 days after the lost date. The weighted score is:

| Signal | Weight |
|---|---:|
| Category match | 30% |
| Title token overlap | 30% |
| Description token overlap | 15% |
| Location token overlap | 15% |
| Date proximity | 10% |

Text is lowercased, tokenized, and common stop words are removed. Jaccard similarity is intersection size divided by union size. A score is a **heuristic ranking**, not a probability, and is not evidence of ownership. No trained ML model is claimed.

### API

| Method | Route | Purpose |
|---|---|---|
| GET | `/api/reports` | Browse reports |
| GET | `/api/reports/:id/matches` | Ranked matching reports |
| POST | `/api/register`, `/api/login`, `/api/logout` | Account/session operations |
| GET | `/api/session` | Current account |
| POST | `/api/reports` | Create an authenticated report |
| POST | `/api/reports/:id/claim` | Private ownership claim |
| GET | `/api/claims` | Claims visible to current account |
| POST | `/api/claims/:id/decision` | Finder approves/rejects claim |
| POST | `/api/reports/:id/close` | Owner resolves report |

### Project structure

```text
FindBack/
├── server.py                  HTTP routing and static serving
├── database.py                Schema, persistence and authorization
├── matcher.py                 Explainable ranking algorithm
├── static/                    Responsive web app
├── tests/test_core.py          Unit and local HTTP integration tests
└── .github/workflows/test.yml  Continuous test workflow
```

## Verify

```bash
python -m unittest discover -s tests -v
node --check static/app.js
```

Tests cover credential hashing/session revocation, deterministic ordering and candidate exclusion, privacy boundaries, duplicate claims, unauthorized decisions, transactional resolution, validation, seed idempotence, and a complete two-account HTTP workflow.

## Scope and limitations

This is a **local development portfolio project**, not a production service. The default server binds to localhost. Browser cookies can be marked Secure with `--secure-cookie` when running behind HTTPS. Production deployment still requires a hardened web server, TLS, request throttling, email verification, moderation, secure operational monitoring, and a suitable backup and retention policy. Reports intentionally do not collect contact details or document images; claim approval confirms only the review outcome and not physical handover. Demo figures are fictional, not real campus usage metrics.

Potential future extensions: campus identity verification, verified pickup counters, semantic embeddings with evaluated datasets, image matching, and notification delivery.

