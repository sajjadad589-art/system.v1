# Pilot: RB1100 as the subscriber source
This is a reader, not an actuator. It never contacts a router, opens a router port,
imports managed Supabase data, or pulls pending commands. It is disabled without
a new distinct runtime ISP_RB1100_SUBSCRIBER_TOKEN. When enabled it disables manual
fixture imports and uses a separate last-snapshot file. Disable the runtime variable
to roll back the pilot without changing router accounts or existing fixtures.

A verified TLS sender on the trusted local network may POST JSON to
/api/pilot/rb1100/subscribers with the dedicated Bearer credential. The payload is an array
in the accounts field. Each row accepts only account, profile and disabled. Empty,
duplicate and oversize listings reject rather than wiping the last known list. No
passwords, notes, IP addresses, payments or renewal dates. The account status
is not an online/logged-in measurement. Never use a router's default plaintext API
across networks; check its installed firmware, certificate support, exact egress path,
account scope, and whether a read-only local adapter is needed. Test one collection
with no cron, firewall, PPPoE changes or public management ports.

The original production frontend remains pinned at b39d6d499200fd600cd626e08013dbcf4fde5e00.
This receiver alone is not a drop-in replacement for its Supabase Auth, REST/RPC or
router-action interfaces. Migrating controls must use a new empty, isolated channel
and separate authorization of intended actions; never attach the legacy command queue.
History/financial restoration is not in scope for this router-source path.
