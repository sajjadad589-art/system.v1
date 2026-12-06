\set ON_ERROR_STOP on
BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL statement_timeout = '25s';

DO $guard$
BEGIN
  IF to_regclass('private.maram_isp_roster_staging_v1') IS NULL
      OR to_regclass('public.subscriptions') IS NULL
      OR inet_server_addr() IS NOT NULL THEN
    RAISE EXCEPTION 'Expected the staged Maram ISP database over its local socket';
  END IF;
END
$guard$;

LOCK TABLE public.subscribers, public.subscriptions, public.router_commands
  IN SHARE ROW EXCLUSIVE MODE;

DO $guard$
BEGIN
  IF (SELECT count(*) FROM private.maram_isp_roster_staging_v1) <> 10
      OR (SELECT count(*) FROM private.maram_isp_roster_staging_v1 WHERE expires_at IS NOT NULL) <> 7
      OR (SELECT count(*) FROM private.maram_isp_roster_staging_v1 WHERE test_only AND expires_at IS NULL) <> 1
      OR EXISTS (SELECT 1 FROM public.subscribers)
      OR EXISTS (SELECT 1 FROM public.subscriptions)
      OR EXISTS (SELECT 1 FROM public.router_commands) THEN
    RAISE EXCEPTION 'Expected ten staged accounts and empty subscriber/subscription/command tables; no change made';
  END IF;
END
$guard$;

-- Preserve unknown values as NULL; no guessed package, speed or activation history.
ALTER TABLE public.subscribers
  ALTER COLUMN download_mbps DROP NOT NULL,
  ALTER COLUMN upload_mbps DROP NOT NULL;
ALTER TABLE public.subscriptions
  ALTER COLUMN package_id DROP NOT NULL,
  ALTER COLUMN activated_at DROP NOT NULL;

INSERT INTO public.subscribers (full_name, phone, pppoe_username, status)
SELECT pppoe_username, '', pppoe_username, 'PENDING'::public.subscriber_status
FROM private.maram_isp_roster_staging_v1;

-- Future expiries are visible, but PENDING records are not enrolled in automatic expiry.
-- Undated accounts have no subscription-expiry row. The physical router state is unchanged.
INSERT INTO public.subscriptions (subscriber_id, expires_at, status)
SELECT s.id, t.expires_at, 'PENDING'::public.subscriber_status
FROM private.maram_isp_roster_staging_v1 t
JOIN public.subscribers s USING (pppoe_username)
WHERE t.expires_at IS NOT NULL;

DO $verify$
BEGIN
  IF (SELECT count(*) FROM public.subscribers WHERE status = 'PENDING') <> 10
      OR (SELECT count(*) FROM public.subscriptions WHERE status = 'PENDING') <> 7
      OR EXISTS (SELECT 1 FROM public.router_commands) THEN
    RAISE EXCEPTION 'Count or queue mismatch; rolled back';
  END IF;
END
$verify$;
NOTIFY pgrst, 'reload schema';
COMMIT;

SELECT 'ISP_ROSTER_VISIBLE' AS result,
       (SELECT count(*) FROM public.subscribers) AS accounts,
       (SELECT count(*) FROM public.subscriptions) AS dated,
       (SELECT count(*) FROM public.router_commands) AS commands;
