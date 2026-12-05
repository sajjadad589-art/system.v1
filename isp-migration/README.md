# Move the original ISP Control deployment to Maram

Source of truth: production Vercel alias `isp-weld.vercel.app`, GitHub commit b39d6d499200fd600cd626e08013dbcf4fde5e00.
Verified the live HTML is byte-identical to this commit's `isp-control/index.html` Git blob.
This migration branch does not change the original application. Do not use the earlier isolated
monitoring prototype as the production app.

## Destination first

Use an isolated Supabase-compatible Docker stack on Maram so the existing Auth, REST/RPC and
Edge Function interfaces survive unchanged; this removes dependence on the managed Supabase
account but keeps its software at Maram. Source PostgreSQL is 17.6. Verify host RAM/disk first
and check target Auth migration head 20261116120000 and Storage head 73 before restore.
Source DB ~762 MB. Check installed extensions: pg_net, pg_cron, Supabase Vault, pgcrypto,
uuid-ossp, pg_stat_statements and plpgsql. Expose no database port; isolate the target and
leave external traffic, scheduled jobs and command delivery off during testing.

## Copy privately, without changing the source

Get an authorized direct or session-pooler database connection in the source dashboard.
Use the official Supabase CLI logical backups (roles, schema, data), in an encrypted private
workspace or server-to-server transfer. Never paste connection strings or put SQL exports in
GitHub. Use an offline encrypted archival backup for history. Restore to a compatible
test stack first, excluding volatile sessions and preventing operational queues or scheduled
jobs from executing. Do not import pending commands or notification outboxes into active
delivery. Preserve history without replay. Four old pending commands have already been canceled;
expiry can enqueue new ones, so recheck at cutover. Establish a verified hold before
exposing production RPCs or allowing router polls.

Validate Auth, RLS, schemas, triggers, relationships and business totals privately.
The source inventory found 43 app tables, 67 app migrations, 21 deployed Edge Functions,
four scheduled jobs, and one Storage object. Restore does not itself deploy those functions or
copy the Storage object bytes. Inspect Edge source manifests and set runtime secrets privately;
rotate target JWT keys and require fresh sign-in. There is no export file or actual secret in
this branch. Compare storage metadata and content integrity separately. Recreate only approved
jobs after safe reconciliation; notifications and writes remain disabled in preflight.

## Publish the version Sajjad already uses

From the authenticated pinned checkout run `bind_release.py` against `isp-control/`, with
`ISP_PUBLIC_ANON_KEY` and the new verified HTTPS API origin. It creates a new local directory,
replaces only references to the old ISP provider origin and client key, refuses a private/service
key, and stops if the original homepage has changed. Test confirmed the CSS was unchanged.
Take care with service-worker caches and use a separate preview hostname first.

After authenticated sign-in and read-only end-to-end checks, compare record counts and totals.
Check host capacity and rollback, preserve the existing deployment during preview, then propose
cutover. Do not change the production hostname, delete source data or enable commands with
any dependency unverified.

Official procedure: https://supabase.com/docs/guides/self-hosting/restore-from-platform
