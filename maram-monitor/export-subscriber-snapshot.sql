-- Run privately in the source ISP project's SQL Editor. Read-only.
-- Copy only the resulting snapshot JSON directly to the authenticated Maram screen.
-- No phone, PPPoE account/secret, IP address, notes, command, notifications or payments.
WITH minimal AS (
  SELECT s.id, s.full_name AS name, p.name AS package,
         s.status::text AS account_status,
         latest.status::text AS subscription_status, latest.expires_at
  FROM public.subscribers s
  LEFT JOIN public.packages p ON p.id=s.package_id
  LEFT JOIN LATERAL (
    SELECT l.status,l.expires_at
    FROM public.subscriptions l
    WHERE l.subscriber_id=s.id
    ORDER BY l.updated_at DESC NULLS LAST, l.expires_at DESC NULLS LAST, l.id
    LIMIT 1
  ) latest ON true
  WHERE s.archived_at IS NULL
)
SELECT jsonb_build_object(
  'as_of',statement_timestamp(),
  'subscribers',coalesce(jsonb_agg(to_jsonb(minimal) ORDER BY id),'[]'::jsonb)
) AS snapshot
FROM minimal;
