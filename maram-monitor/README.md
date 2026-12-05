# ISP Control on Maram: isolated monitoring trial

This Docker service has no dependency on Supabase. It accepts two synthetic device labels
only, stores the last sanitized sample in a separate SQLite volume, and shows it in an
authenticated Arabic dashboard. It is not the subscribers/admin site or the production router API.
It cannot poll/push a router, execute commands, change subscriptions, or send notifications.

## Coolify trial
Create a new application, not an update to the existing ISP production project. Select this
branch, Dockerfile build pack, Base Directory `/maram-monitor`, Dockerfile `/Dockerfile` relative
to that build directory, container port 8080, and HTTP health check `/healthz`. Do not publish
a host port. Use a new restricted HTTPS host with a trusted certificate, ideally inside a private
network or behind a source allowlist; allow the Coolify proxy to reach the container. Mount a
new named volume at `/data`, writable only by container user 10001. Set:
- `ISP_STAGE_USER`: dedicated staging username.
- `ISP_STAGE_PASSWORD`: dedicated random base64url password at least 32 characters.
- `ISP_STAGE_INGEST_TOKEN`: separately generated random base64url token at least 32 characters.
Enter credentials privately as runtime secrets, not in the image, GitHub, or chat. Never use
either credential over untrusted HTTPS. No production configuration or exports are required.

Verify health, authenticate, post a synthetic sample as a controlled test to
`POST /api/demo/sample` with the separate Bearer token and JSON containing
`device` (only `demo-rb951` or `demo-rb1100`), `cpu_percent`, `ram_percent`, `uptime_seconds`.
Check that the dashboard updates, sample survives a container restart, and becomes stale
after 3 minutes without updates. Verify that dashboard and ingestion credentials cannot
substitute for each other and that legacy command endpoints return 404. Run local tests with
`python3 -m unittest -v` from this directory. Removing this trial has no effect on production.

## Production cutover gates
1. Audit the existing frontend and exact backend contracts. Inventory auth, subscriber
   and payment state, router telemetry, message delivery and scheduled jobs separately.
   Keep the current Vercel and Supabase deployment serving its existing clients until a
   planned cutover; leave PPPoE and router settings unchanged.
2. Recreate authorized read-only router telemetry and tests on Maram separately from this
   demo endpoint. First use fabricated inputs; then one approved read-only path. Do not add a
   dispatch endpoint to the monitoring service. Compare independent observations and mark stale
   data as stale rather than reporting a tower outage.
3. Design a protected, approved export for only the authoritative application records to the new
   project database. Reconcile row counts, subscriber/plan/payment state and access permissions
   on an isolated restore before using any real account. No live exports in this trial. Do not
   transfer passwords, credentials, active sessions, pending execution queues or notification
   outboxes to the trial. Plan any necessary re-enrollment or rotation separately.
4. Before increasing quota, switching endpoints, or the scheduled Supabase refill, agree on a
   temporary command-delivery hold for the old production poll paths. Automatic expiry jobs
   can enqueue more actions even during the quota restriction. Do not replay a queue, disable
   the expiry job, or change live subscriptions as a side effect of testing. Reconcile expiry
   actions explicitly before any production control is restored.
5. Switch only after monitoring, authentication, data consistency and rollback checks pass.
   Rollback must not reactivate stale queues. Keep controls and outbound messaging disabled
   by default until a separate acceptance check and explicit approval.
