# Deployment Dashboard

A self-hosted web dashboard for managing and deploying Dockerized projects on a Linux host. Built with FastAPI and vanilla JS — no framework dependencies.

## Features

- **Project cards** — one card per project showing current git branch, last commit, last deploy time, and run time
- **One-click deploy** — runs the configured script and streams output live via Server-Sent Events
- **Deploy history** — last 5 deploys per project stored persistently, with full log output
- **Docker logs** — view the last 100 lines of `docker compose logs` (all services) run in each project's folder, inline
- **Update detection** — each deploy reports whether it actually updated the app. A project's own deploy script can say so explicitly by printing a `##DEPLOY_STATUS:UPDATED##` or `##DEPLOY_STATUS:NO_CHANGE##` marker line (see **Update Detection** below); if it doesn't, the dashboard falls back to checking whether the project's `api` container ID/start-time actually changed. Shown live and in history.
- **Download logs** — save deploy output or Docker logs as a `.txt` file
- **Safe self-redeploy** — redeploying the dashboard itself builds the new image first, then hands the container swap off to the Docker host so the process survives the container going down. The UI polls for the service coming back and reloads automatically
- **Deploy guards** — only one deploy runs at a time per project; the Deployment Helper blocks all other deploys while it's redeploying, and vice versa
- **Leave warning** — the browser prompts before closing/navigating away during an active deploy
- **Daily schedule** — optionally redeploy projects automatically at a single global time each day, one after another. Every project is excluded by default; opt individual projects in from the admin panel. Deployment Helper runs first if it's included, and the schedule resumes correctly even if its own redeploy restarts the container mid-run

## Tech Stack

| Layer | Technology |
|---|---|
| Backend | Python 3.12, FastAPI, uvicorn |
| Frontend | Vanilla HTML/CSS/JS (no framework) |
| Streaming | Server-Sent Events (SSE) |
| Container | Docker + Docker Compose |

## Project Configuration

Projects are managed from the web UI — click **⚙ Manage** in the header, log in with `ADMIN_PASSWORD`, and add/edit/delete projects (name, path, deploy script). Configuration is stored in `./data/projects.json`.

No password is required to view the dashboard or run deploys — only to change project configuration.

Projects are displayed alphabetically, with **Deployment Helper** always pinned last if present.

Copy `.env.example` to `.env` and set `ADMIN_PASSWORD`. The `PROJECT_N_*` vars in `.env.example` are legacy — they're only read once, the very first time the app starts with no `./data/projects.json` present, to seed the initial list.

## Setup

### 1. Clone and configure

```bash
git clone <repo-url> /media/docker/deployment-helper
cd /media/docker/deployment-helper
cp .env.example .env
# Edit .env with your projects
```

### 2. Add volume mounts

For each project path in your `.env`, add a matching volume mount in `docker-compose.yml`:

```yaml
volumes:
  - /media/docker/my-app:/media/docker/my-app
```

Or mount the entire parent directory if all projects share a common root:

```yaml
volumes:
  - /media/docker:/media/docker
```

### 3. Deploy

```bash
./rebuild.sh
```

The dashboard will be available at `http://localhost:8089`.

## Adding This App to Its Own Dashboard

Add an entry to `.env`:

```env
PROJECT_N_NAME=Deployment Helper
PROJECT_N_PATH=/media/docker/deployment-helper
PROJECT_N_SCRIPT=./rebuild.sh
```

> **Note:** The deploy button for Deployment Helper is disabled while any other deploy is running, and all other deploy buttons are disabled while Deployment Helper is redeploying.

## Data & Logs

Deploy history is stored in `./data/history.json` (a bind-mounted folder alongside the project). This file is gitignored and persists across container restarts.

## Daily Schedule

From the admin panel (**⚙ Manage**), set a run time and timezone (an IANA name like `America/New_York`, or click **Use my browser's timezone**) under **Daily Schedule**, then check **Include in daily schedule** on each project you want deployed automatically. All other projects are left alone.

The timezone matters because the container's system clock is typically UTC regardless of where you are — without an explicit timezone, "2am" would run at 2am UTC, not 2am local. Defaults to UTC if left unset.

At the configured time, every day, the app deploys each opted-in project sequentially — Deployment Helper first if it's included, then the rest alphabetically. Progress is persisted to `./data/schedule_run.json`, so if deploying Deployment Helper restarts the container partway through, the remaining projects still run once it comes back up. Activity is logged to `./data/schedule.log`.

This runs entirely inside the app — no host cron job is needed.

**Run now** in the same section starts the run immediately, with the same order and email settings. It doesn't replace that day's scheduled run.

### Email report

With `SMTP_HOST` and `SMTP_FROM` set in `.env`, the nightly run can email a summary table. Recipients come from the **Daily Schedule** settings, or `SMTP_TO` if that field is blank.

The same settings section controls when an email is sent (updated, failed, skipped, unknown status, every run, or a weekly check-in) and what it contains (which apps are listed, error highlighting, log lines from failed apps, summary subject, latest commit and run time). Log lines are copied into the email as printed, so turn that option off if a deploy script prints secrets.

The weekly check-in goes out after a scheduled run when no report has been sent for 7 days. It can't be sent if no run happens. **Send test email** uses your saved settings.

## Update Detection

For each deploy, the dashboard tries to determine whether anything actually changed — not just whether the script exited successfully.

**Preferred: have the deploy script say so explicitly.** Print exactly one of these lines to stdout as soon as the script knows which case applies (typically right after comparing git commits, before building/restarting):

```
##DEPLOY_STATUS:UPDATED##
##DEPLOY_STATUS:NO_CHANGE##
```

This is independent of the exit code — a script can print `NO_CHANGE` and still exit 0 (nothing to do is not a failure), or print `UPDATED` and later fail during the build (the dashboard still reports a failure from the exit code, but knows an update was attempted). If the script prints the marker more than once, the last one wins.

**Fallback: automatic container check.** If a script never prints the marker, the dashboard checks whether the project's `api` service container (via `docker compose ps` + `docker inspect`) actually got a new container ID or start time before vs. after the deploy. This works out of the box with no changes to existing scripts, but only if the service is literally named `api` and the project uses Docker Compose.

Deployment Helper's own deploys are the exception: without a marker, the dashboard compares the git commit before and after.

If neither signal is available, "Updated" shows as unknown rather than guessing.


## Staying signed in

**Remember me** is checked by default and keeps you signed in for 30 days, including across redeploys. Unchecked, you are signed out when the browser closes, or after 8 hours. Changing the password or the SSO allowlist in `.env` signs everyone out.

## Single Sign-On

The admin panel can use any OpenID Connect provider. Set the `OIDC_*` values from `.env.example`, then run `./rebuild.sh --force`. `OIDC_REDIRECT_URI` must be the public address of this dashboard followed by `/api/admin/oidc/callback`, and you need to browse the dashboard at that same address when signing in.

SSO works alongside the password login. Set `PASSWORD_LOGIN_ENABLED=false` to allow SSO only; if SSO then stops working, set it back to `true` in `.env` to get back in.

Authelia client example (under `identity_providers.oidc.clients`):

```yaml
- client_id: deployment-helper
  client_name: Deployment Helper
  client_secret: '$pbkdf2-sha512$...'   # authelia crypto hash generate pbkdf2 --random
  authorization_policy: two_factor
  require_pkce: true
  pkce_challenge_method: S256
  redirect_uris:
    - https://deploy.example.com/api/admin/oidc/callback
  scopes: [openid, profile, email, groups]
  token_endpoint_auth_method: client_secret_basic
```

Put the plain-text secret in `OIDC_CLIENT_SECRET` and the hashed one in Authelia. Logging out of the dashboard does not log you out of the provider.

## Security

- Exposed via Cloudflare Tunnel + Cloudflare Access; the only in-app login protects the admin panel (password and/or SSO)
- Only executes scripts explicitly listed in `.env` — no arbitrary command execution
- The Docker socket is mounted read-write to allow deploy scripts to run `docker`/`docker compose` commands
