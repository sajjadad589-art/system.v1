# Private subscriber snapshot on Maram

Deploy the test branch first, then verify the protected Subscribers page redirects logged-out sessions. Use synthetic data before real data. Set ISP_STAGE_SUBSCRIBER_IMPORT=true only as a runtime variable during the import window; deployments without it retain read access but reject writes.

For an authorized snapshot, run export-subscriber-snapshot.sql in the source ISP project's SQL Editor and copy only the single JSON result directly into the authenticated Maram Subscribers page over verified HTTPS. Never send the result to chat, email, GitHub, or deployment logs. Compare the displayed active/unarchived row count with the source before turning the runtime import flag back off. The Maram SQLite volume holds the latest dated snapshot, not live online status. Reductions or updates to the snapshot do not affect Supabase, accounts or routers. No implementation here enqueues or transmits router commands. Do not place the live export in an artifact or enable additional privileges on the source database.

The existing production command queue is a separate system. A previous cancellation is a point-in-time action, not a guard against future automatic expiries. Do not replay old actions or claim the production control channel has migrated.
