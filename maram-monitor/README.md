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
- `ISP_STAGE_ORIGIN`: exact test HTTPS origin, no trailing slash.
- `ISP_STAGE_PIN`: owner-chosen six ASCII digits, distinct from the authenticator code. Avoid obvious patterns.
- `ISP_STAGE_TOTP_SECRET`: separately generated Base32 setup key (at least 20 random bytes, uppercase and no padding). Add it by setup key to an authenticator as time based, SHA-1, six digits, 30 seconds. Generate it privately, for example with `python3 -c "import base64,secrets; print(base64.b32encode(secrets.token_bytes(20)).decode())"`. Neither send the setup key nor share the screen containing it.
- `ISP_STAGE_INGEST_TOKEN`: independent random base64url token of at least 32 characters. Keep it outside the user login flow.

Remove the superseded `ISP_STAGE_USER` and `ISP_STAGE_PASSWORD` from this trial if previously entered.
The login form requires PIN + current TOTP; it does not use Cloudflare or email.
The same TOTP cannot be used twice. Five failed combinations trigger a shared, persistent
15-minute lock. One-hour encrypted-in-transit, HttpOnly session cookies require trusted HTTPS.
In Coolify, remove the generated HTTP domain and do not publish a host port. Retain the
private persistent volume: it stores high-water marks and rate-limit state as well as telemetry.
Keep the proxy restricted to the chosen hostname. For production, consider a separate edge request
limit to reduce deliberate lockouts and reassess administrator authentication before enabling control.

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

## Opt-in RB951 read-only pilot

The pilot is off by default. To enable its receiver, configure `ISP_RB951_TELEMETRY_TOKEN`
with a dedicated random base64url runtime secret (32–128 characters) and redeploy only this application.
Do not reuse the demo key, an old Supabase device token, or the login secrets. Keep the independently
verified HTTPS URL and persistent volume.

The only new operation is `POST /api/pilot/rb951/telemetry` with its own Bearer token and
`application/json` containing exactly `cpu_percent`, `ram_percent`, and `uptime_seconds` as numbers
(uptime an integer in seconds). The receiver assigns the fixed RB951 identity and a server timestamp.
Use a 60-second interval for any later approved reporter. Samples less than 30 seconds apart
receive 429; a sample older than 180 seconds is stale, not evidence of a service outage. Real
pilot samples use separate storage and never overwrite demo samples. Reverse-proxy routing only,
no command polling/dispatch, firewall changes, subscriber information or production credential migration.

Before onboarding, confirm the exact RB951 RouterOS version and a client path that verifies the
HTTPS certificate. Do not downgrade or disable certificate validation. First observe one verified
report and compare CPU/RAM against the trusted local management view. Do not replace existing
scripts, destinations, or schedulers as part of the first test. Roll back the isolated receiver by
removing this runtime variable and redeploying; remove any separately authorized reporter at its
source. This does not retire production Supabase.

The Maram dashboard now uses the existing ISP Control palette and navigation layout for monitoring. Live and fabricated readings are shown separately. The view polls by refreshing every 30 seconds; this does not schedule the router to report. Unmigrated sections are labelled, not simulated as connected.

The original ISP Control stylesheet and shell are carried from isp-control-web. The overview and Devices pages use their original card structures; inactive sections and command controls stay disabled. Legacy scripts and remote assets are not loaded. The original image server currently rejects the icon request, so an initials badge is used temporarily.
