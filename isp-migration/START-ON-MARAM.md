# Initialize only the isolated PostgreSQL 17 restore target

Run maram-restore-bootstrap.sh as an administrator on Maram (not inside an existing application container). It creates a distinct Docker Compose project and private directory; it does not open a public port, start an API gateway, use any old project credential, transfer SQL data, enable cron, or reach any router. It uses the official Supabase self-host release pinned to a commit. Existing containers are left alone. The last expected marker is ISP_RESTORE_READY. Existing target directories cause an early stop; don't delete anything to retry without checking what exists.

The bootstrap has been verified for shell syntax, template rendering, randomly generated secrets, Postgres 17 image selection, no published host ports, internal networking, and disabled cron. The actual Maram container startup must be verified separately. Restore and compatibility verification require access to an authorized source Supabase direct/session-pooler connection. Use a private shell; never send the connection string or SQL exports in chat or GitHub.

Starting only the database is not a replacement ISP service. Once the isolated database accepts the private restore, provision the original compatible Auth/RPC/Edge services and handle Storage, command queue, and cron explicitly before cutover.
