# SpeakerPulse

Browser-based audience interaction website. Three connected routes: `/admin`, `/join/{code}`, `/speaker/{id}`. No demo sessions or credentials are included.

## Run on your own computer (local testing only)

Install Python 3.11+ and then run `python -m pip install -r requirements.txt` in this folder.

PowerShell (Windows):

```powershell
$env:ADMIN_PASSWORD = 'choose-your-own-long-password'
$env:PUBLIC_ORIGIN = 'http://127.0.0.1:8000'
$env:PRODUCTION = '0'
python -m uvicorn app:app --host 127.0.0.1 --port 8000
```

macOS/Linux:

```sh
ADMIN_PASSWORD='choose-your-own-long-password' PUBLIC_ORIGIN='http://127.0.0.1:8000' PRODUCTION=0 python -m uvicorn app:app --host 127.0.0.1 --port 8000
```

Open http://127.0.0.1:8000. Local QR codes are for development only and will not work from a different network. Do not share them as event QR codes.

## Public website deployment (required for actual events)

This version uses a FastAPI service with a SQLite database on a **persistent disk**, not browser local storage. It is suitable for a single-instance deployment. A Dockerfile and a Render blueprint are supplied as one possible deployment route; a comparable persistent-volume host can be used instead.

1. Upload the contents of this folder to a private Git repository. Do not commit `.env`, passwords or database files.
2. Create a Docker web service on a host that supplies HTTPS and a persistent volume. Use the included Dockerfile. Mount a persistent disk at `/data` and configure the service to use one instance. The Render blueprint is an optional starting point; plan availability and cost must be checked with the host.
3. Set the server environment variables in the host's secure settings: `ADMIN_PASSWORD` (at least 12 characters, unique), `PUBLIC_ORIGIN` (the exact assigned public HTTPS origin, no path or trailing slash), `DATABASE_PATH=/data/speakerpulse.db`, `PRODUCTION=1`. The host sets `PORT` or the default is 8000. If the origin isn't assigned before deployment, set it once the host provides the URL and redeploy.
4. Verify `/health` returns `ok:true`, `admin_configured:true`, `public_origin_configured:true`. Open the public website, sign in and create a session. Scan the public QR with a second phone on mobile data. The speaker QR opens the protected sign-in page on an unauthenticated device.
5. Submit reactions and multiple questions from two browsers, answer a question and check the audience status, refresh, test pause/end, test isolated sessions, download reports. Back up `/data/speakerpulse.db` using SQLite's online backup API or stop the service before copying the database plus any WAL files.

The project does not need Supabase for this architecture. Do not deploy the static folder alone; the API and persistent disk are mandatory. For multi-instance/horizontal scale, migrate to PostgreSQL with a shared pub/sub layer and a dedicated display scheduler; SQLite local disks cannot be shared across replicas. Configure trusted proxy IPs according to the deployment host before relying on IP rate limits. Do not enter confidential patient data in this general event tool.

## Implementation and limitations

- Server-controlled shared data, session isolation, HttpOnly cookies, origin checking, parameterized SQL, rate limiting, server-side admin authorization, unique submission nonces, moderation, QR downloads, CSV/XLSX exports, persistent queue and display history.
- SSE session revision notifications with polling fallback, plus a speaker poll for animation slots. SQLite WAL and indexed queues. The map is a generalized Natural Earth low-resolution outline of Oman including Musandam (public domain), not survey-grade geography. Bubble positioning attempts to stay inside the map and avoid collisions. Very long text or a very small viewport may leave an item hidden; display history records slot assignment, not confirmed rendering. Large text and multi-display fairness need additional testing. Reaction aggregation displays counts while retaining individual records; it does not merge all queue entries.
- The admin UI is bilingual in core navigation; some advanced settings, error messages and reports are still English or mixed language. The admin history is paginated. Reports include counts and top reactions, not a dedicated trend chart. Question status uses submitted (pending moderation), waiting and answered. Optional nicknames are stored but not shown publicly.
- Public hosting, physical-device QR scanning, production load testing, security audit, and multi-instance operation have not been performed. No public URL is included. This is an implementation starter, not a claim of production certification. Use a load test and verify all acceptance criteria before a large conference. The default server has one configured administrator account; separate administrator accounts/password recovery are not included.

## Map attribution

Natural Earth, 1:110m Admin 0 Countries (public domain). Generalized geographic boundary for visual use only.
