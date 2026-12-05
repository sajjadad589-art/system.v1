# Production migration readiness (read-only inventory)

On 2026-12-05, source inspection found 43 application tables across the public/private schemas and 21 deployed Edge Functions. This is not an export and includes no data or credentials.

The current Maram candidate covers only synthetic monitoring. To replace the live ISP Control site, keep two independent acceptance tracks: authenticated business workflows and read-only router visibility. No control or messaging on either track until separately accepted.

| Source record set | Dependencies verified in source catalog | Destination and checks |
| --- | --- | --- |
| profiles | auth.users | Re-enroll administrators with MFA; preserve roles through an explicit mapping; never move active sessions. |
| packages | none in public app schema | Restore first; compare IDs, prices, periods and active flags. |
| routers | none in public app schema | Keep a restricted mapping of router identities; re-enroll with new credentials only in a separately approved cutover. |
| subscribers | packages, routers | Import only necessary business fields through a private channel; validate package/router references and access policies. |
| subscriptions | packages, subscribers | Reconcile dates and lifecycle states with operators; do not generate actuator jobs during import. |
| payments | packages, subscribers, auth.users | Preserve amounts, original dates and audit attribution through an explicit mapping. Verify totals per period; never fall back to an arbitrary administrator for unmapped historical users. |

RLS is enabled for all six verified tables; target authorization must pass negative as well as positive tests. Snapshot production only using an authorized encrypted server-to-server method; no private data in GitHub, Coolify logs, or chat. Preserve a reversible, restricted backup. Do not copy router commands, tokens, secrets, notification outboxes, or bootstrap credentials into an active migration target. Legacy automatic expiry can still enqueue actions while Supabase is quota-blocked. For the activation window, review a verified command hold separately from any change to billing; do not restart or kill subscriptions as a side effect of migration. Unlink, then retire only this ISP project after business and telemetry acceptance, rollback verification, and an explicit retention/deletion decision. Do not operate on the whole Supabase organization.
