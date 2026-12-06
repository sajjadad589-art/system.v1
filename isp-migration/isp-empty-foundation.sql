-- Initial ISP DDL only. Zero imported records, seeds, external endpoints or schedules.
-- Requires a fresh, private, fully initialized Maram target. Never run on production.
begin;
do $isp_guard$
begin
  if current_user <> 'postgres' or current_setting('cron.launch_active_jobs',true) is distinct from 'off'
     or inet_server_addr() is not null
     or to_regclass('public.profiles') is not null
     or to_regclass('auth.users') is null
     or not exists (select 1 from pg_roles where rolname='supabase_auth_admin') then
       raise exception 'Target must be a fresh, scheduler-disabled Maram database reached over a local socket';
  end if;
end
$isp_guard$;

create extension if not exists pgcrypto with schema extensions;

create schema if not exists private;
revoke all on schema private from public;
grant usage on schema private to authenticated;

create type public.app_role as enum ('OWNER','MANAGER','CASHIER','VIEWER');
create type public.subscriber_status as enum ('ACTIVE','EXPIRED','SUSPENDED','PENDING');
create type public.queue_status as enum ('PENDING','EXECUTING','COMPLETED','RETRY','FAILED');

create table public.profiles (
  id uuid primary key references auth.users(id) on delete cascade,
  email text not null,
  full_name text,
  role public.app_role not null,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create table public.user_invites (
  id uuid primary key default gen_random_uuid(),
  email text not null,
  role public.app_role not null default 'VIEWER',
  created_by uuid references auth.users(id),
  created_at timestamptz not null default now(),
  used_at timestamptz
);
create unique index user_invites_email_pending_idx on public.user_invites ((lower(email))) where used_at is null;

create table private.bootstrap_config (
  singleton boolean primary key default true check (singleton),
  initial_owner_token_hash text,
  owner_claimed boolean not null default false,
  created_at timestamptz not null default now()
);

create table public.packages (
  id uuid primary key default gen_random_uuid(),
  name text not null unique,
  price_iqd bigint not null check (price_iqd >= 0),
  download_mbps integer not null check (download_mbps > 0),
  upload_mbps integer not null check (upload_mbps > 0),
  duration_hours integer not null default 720 check (duration_hours > 0),
  router_profile_name text,
  active boolean not null default true,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create table public.subscribers (
  id uuid primary key default gen_random_uuid(),
  full_name text not null,
  phone text not null,
  pppoe_username text not null unique,
  package_id uuid references public.packages(id),
  download_mbps integer not null check (download_mbps > 0),
  upload_mbps integer not null check (upload_mbps > 0),
  status public.subscriber_status not null default 'PENDING',
  is_online boolean not null default false,
  current_ip inet,
  session_started_at timestamptz,
  last_seen_at timestamptz,
  notes text,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);
create index subscribers_status_idx on public.subscribers(status);
create index subscribers_phone_idx on public.subscribers(phone);

create table private.subscriber_secrets (
  subscriber_id uuid primary key references public.subscribers(id) on delete cascade,
  pppoe_password text not null,
  updated_at timestamptz not null default now()
);

create table public.subscriptions (
  id uuid primary key default gen_random_uuid(),
  subscriber_id uuid not null unique references public.subscribers(id) on delete cascade,
  package_id uuid not null references public.packages(id),
  activated_at timestamptz not null,
  expires_at timestamptz not null,
  status public.subscriber_status not null,
  updated_at timestamptz not null default now()
);
create index subscriptions_expires_idx on public.subscriptions(expires_at);
create index subscriptions_status_idx on public.subscriptions(status);

create table public.payments (
  id uuid primary key default gen_random_uuid(),
  subscriber_id uuid not null references public.subscribers(id),
  package_id uuid references public.packages(id),
  amount_iqd bigint not null check (amount_iqd >= 0),
  package_name_snapshot text not null,
  package_price_snapshot bigint not null,
  download_mbps_snapshot integer not null,
  upload_mbps_snapshot integer not null,
  duration_hours_snapshot integer not null,
  paid_at timestamptz not null default now(),
  old_expiry timestamptz,
  new_expiry timestamptz not null,
  staff_user_id uuid references auth.users(id),
  notes text,
  idempotency_key text unique
);
create index payments_paid_at_idx on public.payments(paid_at);
create index payments_subscriber_idx on public.payments(subscriber_id);

create table public.routers (
  id uuid primary key default gen_random_uuid(),
  name text not null,
  model text not null default 'MikroTik RB1100AHx4',
  routeros_version text,
  management_ip inet not null default '10.10.5.1',
  wan_interface text not null default 'ether1',
  distribution_interface text not null default 'ether4',
  internet_provider text not null default 'HRiNS FTTH',
  line_speed_mbps integer not null default 180,
  router_status text not null default 'OFFLINE' check (router_status in ('ONLINE','OFFLINE')),
  internet_status text not null default 'OFFLINE' check (internet_status in ('ONLINE','OFFLINE')),
  wireguard_status text not null default 'OFFLINE' check (wireguard_status in ('ONLINE','OFFLINE')),
  uptime_seconds bigint,
  cpu_load numeric,
  ram_used_percent numeric,
  temperature_c numeric,
  wan_ip inet,
  pppoe_active_sessions integer not null default 0,
  download_mbps numeric not null default 0,
  upload_mbps numeric not null default 0,
  ntp_ok boolean,
  last_seen_at timestamptz,
  adapter_mode text not null default 'MOCK' check (adapter_mode in ('MOCK','ROUTEROS')),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create table public.router_commands (
  id uuid primary key default gen_random_uuid(),
  router_id uuid not null references public.routers(id) on delete cascade,
  subscriber_id uuid references public.subscribers(id) on delete cascade,
  type text not null check (type in (
    'CREATE_PPPOE','UPDATE_PPPOE','UPDATE_SPEED','ENABLE_PPPOE','DISABLE_PPPOE',
    'DISCONNECT_SESSION','SET_EXPIRY','REMOVE_EXPIRY','SYNC_SUBSCRIBER','FULL_SYNC'
  )),
  payload jsonb not null default '{}'::jsonb,
  status public.queue_status not null default 'PENDING',
  retry_count integer not null default 0,
  idempotency_key text unique,
  created_at timestamptz not null default now(),
  executed_at timestamptz,
  error text
);
create index router_commands_queue_idx on public.router_commands(status, created_at);

create table public.whatsapp_notifications (
  id uuid primary key default gen_random_uuid(),
  subscriber_id uuid references public.subscribers(id) on delete cascade,
  phone text not null,
  type text not null check (type in ('ACTIVATED','EXPIRY_3_DAYS','EXPIRY_1_DAY','EXPIRED','RENEWED','MANUAL')),
  scheduled_at timestamptz not null default now(),
  sent_at timestamptz,
  status public.queue_status not null default 'PENDING',
  message_id text,
  retry_count integer not null default 0,
  error text,
  dedupe_key text unique,
  created_at timestamptz not null default now()
);
create index whatsapp_queue_idx on public.whatsapp_notifications(status, scheduled_at);

create table public.speed_history (
  id uuid primary key default gen_random_uuid(),
  subscriber_id uuid not null references public.subscribers(id) on delete cascade,
  old_download_mbps integer not null,
  old_upload_mbps integer not null,
  new_download_mbps integer not null,
  new_upload_mbps integer not null,
  changed_by uuid references auth.users(id),
  changed_at timestamptz not null default now()
);

create table public.audit_logs (
  id uuid primary key default gen_random_uuid(),
  actor_user_id uuid references auth.users(id),
  action text not null,
  entity_type text not null,
  entity_id uuid,
  subscriber_id uuid references public.subscribers(id) on delete set null,
  old_values jsonb,
  new_values jsonb,
  created_at timestamptz not null default now()
);
create index audit_logs_created_idx on public.audit_logs(created_at desc);

create table public.settings (
  key text primary key,
  value jsonb not null,
  description text,
  updated_by uuid references auth.users(id),
  updated_at timestamptz not null default now()
);


create or replace function private.current_role()
returns public.app_role
language sql
stable
security definer
set search_path = ''
as $$
  select p.role from public.profiles p where p.id = auth.uid()
$$;

revoke all on function private.current_role() from public;
grant execute on function private.current_role() to authenticated;

create or replace function private.require_roles(allowed public.app_role[])
returns void
language plpgsql
security definer
set search_path = ''
as $$
declare r public.app_role;
begin
  select private.current_role() into r;
  if r is null or not (r = any(allowed)) then
    raise exception 'Not authorized';
  end if;
end;
$$;
revoke all on function private.require_roles(public.app_role[]) from public;
grant execute on function private.require_roles(public.app_role[]) to authenticated;

create or replace function private.handle_new_user()
returns trigger
language plpgsql
security definer
set search_path = ''
as $$
declare
  cfg private.bootstrap_config%rowtype;
  invite public.user_invites%rowtype;
  chosen_role public.app_role;
  supplied_token text;
begin
  select * into cfg from private.bootstrap_config where singleton = true for update;

  if not cfg.owner_claimed then
    supplied_token := coalesce(new.raw_user_meta_data->>'setup_token','');
    if cfg.initial_owner_token_hash is null
       or extensions.crypt(supplied_token, cfg.initial_owner_token_hash) <> cfg.initial_owner_token_hash then
      raise exception 'Invalid initial setup token';
    end if;
    chosen_role := 'OWNER';
    update private.bootstrap_config
      set owner_claimed = true, initial_owner_token_hash = null
      where singleton = true;
  else
    select * into invite
      from public.user_invites
      where lower(email) = lower(new.email) and used_at is null
      order by created_at desc limit 1
      for update;
    if invite.id is null then
      raise exception 'This email has not been invited';
    end if;
    chosen_role := invite.role;
    update public.user_invites set used_at = now() where id = invite.id;
  end if;

  insert into public.profiles(id,email,full_name,role)
  values (new.id,new.email,new.raw_user_meta_data->>'full_name',chosen_role);

  return new;
end;
$$;
revoke all on function private.handle_new_user() from public;

create trigger on_auth_user_created
after insert on auth.users
for each row execute function private.handle_new_user();

create or replace function public.invite_user(p_email text, p_role public.app_role)
returns uuid
language plpgsql
security definer
set search_path = ''
as $$
declare v_id uuid;
begin
  perform private.require_roles(array['OWNER'::public.app_role]);
  insert into public.user_invites(email,role,created_by)
  values (lower(trim(p_email)),p_role,auth.uid())
  returning id into v_id;
  insert into public.audit_logs(actor_user_id,action,entity_type,entity_id,new_values)
  values (auth.uid(),'USER_INVITE_CREATED','user_invite',v_id,jsonb_build_object('email',lower(trim(p_email)),'role',p_role));
  return v_id;
end;
$$;
revoke all on function public.invite_user(text, public.app_role) from public, anon;
grant execute on function public.invite_user(text, public.app_role) to authenticated;

create or replace function public.activate_subscriber(
  p_full_name text,
  p_phone text,
  p_username text,
  p_password text,
  p_package_id uuid,
  p_notes text default null
)
returns uuid
language plpgsql
security definer
set search_path = ''
as $$
declare
  pkg public.packages%rowtype;
  rid uuid;
  sid uuid;
  exp timestamptz;
begin
  perform private.require_roles(array['OWNER'::public.app_role,'MANAGER'::public.app_role]);
  select * into pkg from public.packages where id=p_package_id and active=true;
  if pkg.id is null then raise exception 'Package not found or disabled'; end if;
  if length(trim(p_password)) < 4 then raise exception 'PPPoE password is too short'; end if;

  exp := now() + make_interval(hours => pkg.duration_hours);

  insert into public.subscribers(full_name,phone,pppoe_username,package_id,download_mbps,upload_mbps,status,notes)
  values(trim(p_full_name),trim(p_phone),trim(p_username),pkg.id,pkg.download_mbps,pkg.upload_mbps,'ACTIVE',p_notes)
  returning id into sid;

  insert into private.subscriber_secrets(subscriber_id,pppoe_password) values(sid,p_password);

  insert into public.subscriptions(subscriber_id,package_id,activated_at,expires_at,status)
  values(sid,pkg.id,now(),exp,'ACTIVE');

  insert into public.payments(
    subscriber_id,package_id,amount_iqd,package_name_snapshot,package_price_snapshot,
    download_mbps_snapshot,upload_mbps_snapshot,duration_hours_snapshot,old_expiry,new_expiry,staff_user_id,notes
  ) values(
    sid,pkg.id,pkg.price_iqd,pkg.name,pkg.price_iqd,pkg.download_mbps,pkg.upload_mbps,
    pkg.duration_hours,null,exp,auth.uid(),'Initial activation'
  );

  select id into rid from public.routers order by created_at limit 1;
  insert into public.router_commands(router_id,subscriber_id,type,payload,idempotency_key)
  values
    (rid,sid,'CREATE_PPPOE',jsonb_build_object('username',trim(p_username),'profile',pkg.router_profile_name,'download_mbps',pkg.download_mbps,'upload_mbps',pkg.upload_mbps),
      'activate:create:'||sid::text),
    (rid,sid,'SET_EXPIRY',jsonb_build_object('expires_at',exp),
      'activate:expiry:'||sid::text||':'||extract(epoch from exp)::bigint::text);

  insert into public.whatsapp_notifications(subscriber_id,phone,type,dedupe_key)
  values(sid,trim(p_phone),'ACTIVATED','activated:'||sid::text);

  insert into public.audit_logs(actor_user_id,action,entity_type,entity_id,subscriber_id,new_values)
  values(auth.uid(),'SUBSCRIBER_ACTIVATED','subscriber',sid,sid,
    jsonb_build_object('full_name',trim(p_full_name),'phone',trim(p_phone),'username',trim(p_username),'package_id',pkg.id,'expires_at',exp));

  return sid;
end;
$$;
revoke all on function public.activate_subscriber(text,text,text,text,uuid,text) from public, anon;
grant execute on function public.activate_subscriber(text,text,text,text,uuid,text) to authenticated;

create or replace function public.renew_subscriber(
  p_subscriber_id uuid,
  p_package_id uuid,
  p_notes text default null,
  p_idempotency_key text default null
)
returns timestamptz
language plpgsql
security definer
set search_path = ''
as $$
declare
  pkg public.packages%rowtype;
  sub public.subscribers%rowtype;
  current_sub public.subscriptions%rowtype;
  rid uuid;
  old_exp timestamptz;
  new_exp timestamptz;
  base_time timestamptz;
  existing_exp timestamptz;
begin
  perform private.require_roles(array['OWNER'::public.app_role,'MANAGER'::public.app_role,'CASHIER'::public.app_role]);

  if p_idempotency_key is not null then
    select new_expiry into existing_exp from public.payments where idempotency_key=p_idempotency_key;
    if existing_exp is not null then return existing_exp; end if;
  end if;

  select * into pkg from public.packages where id=p_package_id and active=true;
  select * into sub from public.subscribers where id=p_subscriber_id;
  select * into current_sub from public.subscriptions where subscriber_id=p_subscriber_id for update;
  if pkg.id is null or sub.id is null then raise exception 'Subscriber or package not found'; end if;

  old_exp := current_sub.expires_at;
  base_time := case when current_sub.expires_at is not null and current_sub.expires_at > now() then current_sub.expires_at else now() end;
  new_exp := base_time + make_interval(hours => pkg.duration_hours);

  update public.subscriptions
    set package_id=pkg.id, expires_at=new_exp, status='ACTIVE', updated_at=now()
    where subscriber_id=p_subscriber_id;

  update public.subscribers
    set package_id=pkg.id, download_mbps=pkg.download_mbps, upload_mbps=pkg.upload_mbps,
        status='ACTIVE', updated_at=now()
    where id=p_subscriber_id;

  insert into public.payments(
    subscriber_id,package_id,amount_iqd,package_name_snapshot,package_price_snapshot,
    download_mbps_snapshot,upload_mbps_snapshot,duration_hours_snapshot,old_expiry,new_expiry,
    staff_user_id,notes,idempotency_key
  ) values(
    p_subscriber_id,pkg.id,pkg.price_iqd,pkg.name,pkg.price_iqd,pkg.download_mbps,pkg.upload_mbps,
    pkg.duration_hours,old_exp,new_exp,auth.uid(),p_notes,p_idempotency_key
  );

  select id into rid from public.routers order by created_at limit 1;
  insert into public.router_commands(router_id,subscriber_id,type,payload,idempotency_key)
  values
    (rid,p_subscriber_id,'ENABLE_PPPOE','{}'::jsonb,'renew:enable:'||p_subscriber_id::text||':'||extract(epoch from new_exp)::bigint::text),
    (rid,p_subscriber_id,'UPDATE_SPEED',jsonb_build_object('download_mbps',pkg.download_mbps,'upload_mbps',pkg.upload_mbps),
      'renew:speed:'||p_subscriber_id::text||':'||extract(epoch from new_exp)::bigint::text),
    (rid,p_subscriber_id,'SET_EXPIRY',jsonb_build_object('expires_at',new_exp),
      'renew:expiry:'||p_subscriber_id::text||':'||extract(epoch from new_exp)::bigint::text)
  on conflict (idempotency_key) do nothing;

  insert into public.whatsapp_notifications(subscriber_id,phone,type,dedupe_key)
  values(p_subscriber_id,sub.phone,'RENEWED','renewed:'||p_subscriber_id::text||':'||extract(epoch from new_exp)::bigint::text)
  on conflict (dedupe_key) do nothing;

  insert into public.audit_logs(actor_user_id,action,entity_type,entity_id,subscriber_id,old_values,new_values)
  values(auth.uid(),'SUBSCRIPTION_RENEWED','subscription',current_sub.id,p_subscriber_id,
    jsonb_build_object('expires_at',old_exp),
    jsonb_build_object('expires_at',new_exp,'package_id',pkg.id,'amount_iqd',pkg.price_iqd));

  return new_exp;
end;
$$;
revoke all on function public.renew_subscriber(uuid,uuid,text,text) from public, anon;
grant execute on function public.renew_subscriber(uuid,uuid,text,text) to authenticated;

create or replace function public.change_subscriber_speed(
  p_subscriber_id uuid,
  p_download_mbps integer,
  p_upload_mbps integer,
  p_disconnect boolean default true
)
returns void
language plpgsql
security definer
set search_path = ''
as $$
declare
  sub public.subscribers%rowtype;
  rid uuid;
  stamp bigint;
begin
  perform private.require_roles(array['OWNER'::public.app_role,'MANAGER'::public.app_role]);
  if p_download_mbps <= 0 or p_upload_mbps <= 0 then raise exception 'Invalid speed'; end if;
  select * into sub from public.subscribers where id=p_subscriber_id for update;
  if sub.id is null then raise exception 'Subscriber not found'; end if;

  update public.subscribers set download_mbps=p_download_mbps,upload_mbps=p_upload_mbps,updated_at=now()
  where id=p_subscriber_id;

  insert into public.speed_history(subscriber_id,old_download_mbps,old_upload_mbps,new_download_mbps,new_upload_mbps,changed_by)
  values(p_subscriber_id,sub.download_mbps,sub.upload_mbps,p_download_mbps,p_upload_mbps,auth.uid());

  select id into rid from public.routers order by created_at limit 1;
  stamp := extract(epoch from clock_timestamp()*1000)::bigint;
  insert into public.router_commands(router_id,subscriber_id,type,payload,idempotency_key)
  values(rid,p_subscriber_id,'UPDATE_SPEED',
    jsonb_build_object('download_mbps',p_download_mbps,'upload_mbps',p_upload_mbps),
    'speed:'||p_subscriber_id::text||':'||stamp::text);
  if p_disconnect then
    insert into public.router_commands(router_id,subscriber_id,type,payload,idempotency_key)
    values(rid,p_subscriber_id,'DISCONNECT_SESSION','{}'::jsonb,
      'speed:disconnect:'||p_subscriber_id::text||':'||stamp::text);
  end if;

  insert into public.audit_logs(actor_user_id,action,entity_type,entity_id,subscriber_id,old_values,new_values)
  values(auth.uid(),'SPEED_CHANGED','subscriber',p_subscriber_id,p_subscriber_id,
    jsonb_build_object('download_mbps',sub.download_mbps,'upload_mbps',sub.upload_mbps),
    jsonb_build_object('download_mbps',p_download_mbps,'upload_mbps',p_upload_mbps));
end;
$$;
revoke all on function public.change_subscriber_speed(uuid,integer,integer,boolean) from public, anon;
grant execute on function public.change_subscriber_speed(uuid,integer,integer,boolean) to authenticated;

create or replace function public.set_subscriber_suspension(
  p_subscriber_id uuid,
  p_suspend boolean
)
returns void
language plpgsql
security definer
set search_path = ''
as $$
declare
  sub public.subscribers%rowtype;
  subs public.subscriptions%rowtype;
  rid uuid;
  stamp bigint;
  target public.subscriber_status;
begin
  perform private.require_roles(array['OWNER'::public.app_role,'MANAGER'::public.app_role]);
  select * into sub from public.subscribers where id=p_subscriber_id for update;
  select * into subs from public.subscriptions where subscriber_id=p_subscriber_id for update;
  if sub.id is null then raise exception 'Subscriber not found'; end if;

  if p_suspend then
    target := 'SUSPENDED';
  else
    if subs.expires_at <= now() then raise exception 'Subscription expired; renew first'; end if;
    target := 'ACTIVE';
  end if;

  update public.subscribers set status=target,updated_at=now() where id=p_subscriber_id;
  update public.subscriptions set status=target,updated_at=now() where subscriber_id=p_subscriber_id;

  select id into rid from public.routers order by created_at limit 1;
  stamp := extract(epoch from clock_timestamp()*1000)::bigint;
  insert into public.router_commands(router_id,subscriber_id,type,payload,idempotency_key)
  values(rid,p_subscriber_id,case when p_suspend then 'DISABLE_PPPOE' else 'ENABLE_PPPOE' end,'{}'::jsonb,
    (case when p_suspend then 'suspend:' else 'activate:' end)||p_subscriber_id::text||':'||stamp::text);
  if p_suspend then
    insert into public.router_commands(router_id,subscriber_id,type,payload,idempotency_key)
    values(rid,p_subscriber_id,'DISCONNECT_SESSION','{}'::jsonb,'suspend:disconnect:'||p_subscriber_id::text||':'||stamp::text);
  end if;

  insert into public.audit_logs(actor_user_id,action,entity_type,entity_id,subscriber_id,old_values,new_values)
  values(auth.uid(),case when p_suspend then 'SUBSCRIBER_SUSPENDED' else 'SUBSCRIBER_ACTIVATED_MANUALLY' end,
    'subscriber',p_subscriber_id,p_subscriber_id,jsonb_build_object('status',sub.status),jsonb_build_object('status',target));
end;
$$;
revoke all on function public.set_subscriber_suspension(uuid,boolean) from public, anon;
grant execute on function public.set_subscriber_suspension(uuid,boolean) to authenticated;

create or replace function public.disconnect_subscriber(p_subscriber_id uuid)
returns uuid
language plpgsql
security definer
set search_path = ''
as $$
declare rid uuid; cid uuid; stamp bigint;
begin
  perform private.require_roles(array['OWNER'::public.app_role,'MANAGER'::public.app_role]);
  select id into rid from public.routers order by created_at limit 1;
  stamp := extract(epoch from clock_timestamp()*1000)::bigint;
  insert into public.router_commands(router_id,subscriber_id,type,payload,idempotency_key)
  values(rid,p_subscriber_id,'DISCONNECT_SESSION','{}'::jsonb,'disconnect:'||p_subscriber_id::text||':'||stamp::text)
  returning id into cid;
  insert into public.audit_logs(actor_user_id,action,entity_type,entity_id,subscriber_id)
  values(auth.uid(),'DISCONNECT_REQUESTED','router_command',cid,p_subscriber_id);
  return cid;
end;
$$;
revoke all on function public.disconnect_subscriber(uuid) from public, anon;
grant execute on function public.disconnect_subscriber(uuid) to authenticated;

create or replace function public.save_package(
  p_id uuid,
  p_name text,
  p_price_iqd bigint,
  p_download_mbps integer,
  p_upload_mbps integer,
  p_duration_hours integer,
  p_router_profile_name text,
  p_active boolean
)
returns uuid
language plpgsql
security definer
set search_path = ''
as $$
declare v_id uuid; old_row public.packages%rowtype;
begin
  perform private.require_roles(array['OWNER'::public.app_role,'MANAGER'::public.app_role]);
  if p_id is null then
    insert into public.packages(name,price_iqd,download_mbps,upload_mbps,duration_hours,router_profile_name,active)
    values(trim(p_name),p_price_iqd,p_download_mbps,p_upload_mbps,p_duration_hours,p_router_profile_name,p_active)
    returning id into v_id;
    insert into public.audit_logs(actor_user_id,action,entity_type,entity_id,new_values)
    values(auth.uid(),'PACKAGE_CREATED','package',v_id,jsonb_build_object('name',p_name,'price_iqd',p_price_iqd,'download_mbps',p_download_mbps,'upload_mbps',p_upload_mbps,'duration_hours',p_duration_hours,'active',p_active));
  else
    select * into old_row from public.packages where id=p_id;
    update public.packages set name=trim(p_name),price_iqd=p_price_iqd,download_mbps=p_download_mbps,
      upload_mbps=p_upload_mbps,duration_hours=p_duration_hours,router_profile_name=p_router_profile_name,
      active=p_active,updated_at=now()
    where id=p_id returning id into v_id;
    insert into public.audit_logs(actor_user_id,action,entity_type,entity_id,old_values,new_values)
    values(auth.uid(),'PACKAGE_UPDATED','package',v_id,
      jsonb_build_object('name',old_row.name,'price_iqd',old_row.price_iqd,'download_mbps',old_row.download_mbps,'upload_mbps',old_row.upload_mbps,'duration_hours',old_row.duration_hours,'active',old_row.active),
      jsonb_build_object('name',p_name,'price_iqd',p_price_iqd,'download_mbps',p_download_mbps,'upload_mbps',p_upload_mbps,'duration_hours',p_duration_hours,'active',p_active));
  end if;
  return v_id;
end;
$$;
revoke all on function public.save_package(uuid,text,bigint,integer,integer,integer,text,boolean) from public, anon;
grant execute on function public.save_package(uuid,text,bigint,integer,integer,integer,text,boolean) to authenticated;

create or replace function public.save_setting(p_key text,p_value jsonb)
returns void
language plpgsql
security definer
set search_path = ''
as $$
declare oldv jsonb;
begin
  perform private.require_roles(array['OWNER'::public.app_role]);
  select value into oldv from public.settings where key=p_key;
  insert into public.settings(key,value,updated_by,updated_at)
  values(p_key,p_value,auth.uid(),now())
  on conflict(key) do update set value=excluded.value,updated_by=excluded.updated_by,updated_at=excluded.updated_at;
  insert into public.audit_logs(actor_user_id,action,entity_type,old_values,new_values)
  values(auth.uid(),'SETTING_UPDATED','setting',jsonb_build_object('key',p_key,'value',oldv),jsonb_build_object('key',p_key,'value',p_value));
end;
$$;
revoke all on function public.save_setting(text,jsonb) from public, anon;
grant execute on function public.save_setting(text,jsonb) to authenticated;

create or replace function private.process_expiries()
returns integer
language plpgsql
security definer
set search_path = ''
as $$
declare rec record; rid uuid; processed integer := 0;
begin
  select id into rid from public.routers order by created_at limit 1;
  for rec in
    select s.id subscriber_id,s.phone,sub.id subscription_id,sub.expires_at
    from public.subscriptions sub
    join public.subscribers s on s.id=sub.subscriber_id
    where sub.status='ACTIVE' and sub.expires_at <= now()
    for update of sub skip locked
  loop
    update public.subscriptions set status='EXPIRED',updated_at=now() where id=rec.subscription_id;
    update public.subscribers set status='EXPIRED',updated_at=now() where id=rec.subscriber_id;

    insert into public.router_commands(router_id,subscriber_id,type,payload,idempotency_key)
    values
      (rid,rec.subscriber_id,'DISABLE_PPPOE','{}'::jsonb,'expire:disable:'||rec.subscriber_id::text||':'||extract(epoch from rec.expires_at)::bigint::text),
      (rid,rec.subscriber_id,'DISCONNECT_SESSION','{}'::jsonb,'expire:disconnect:'||rec.subscriber_id::text||':'||extract(epoch from rec.expires_at)::bigint::text)
    on conflict(idempotency_key) do nothing;

    insert into public.whatsapp_notifications(subscriber_id,phone,type,dedupe_key)
    values(rec.subscriber_id,rec.phone,'EXPIRED','expired:'||rec.subscriber_id::text||':'||extract(epoch from rec.expires_at)::bigint::text)
    on conflict(dedupe_key) do nothing;

    insert into public.audit_logs(action,entity_type,entity_id,subscriber_id,new_values)
    values('SUBSCRIPTION_EXPIRED','subscription',rec.subscription_id,rec.subscriber_id,jsonb_build_object('expires_at',rec.expires_at));
    processed := processed + 1;
  end loop;
  return processed;
end;
$$;
revoke all on function private.process_expiries() from public, anon, authenticated;

create or replace function private.queue_expiry_reminders()
returns integer
language plpgsql
security definer
set search_path = ''
as $$
declare n integer := 0;
begin
  insert into public.whatsapp_notifications(subscriber_id,phone,type,scheduled_at,dedupe_key)
  select s.id,s.phone,'EXPIRY_3_DAYS',now(),'3day:'||s.id::text||':'||extract(epoch from sub.expires_at)::bigint::text
  from public.subscriptions sub join public.subscribers s on s.id=sub.subscriber_id
  where sub.status='ACTIVE' and sub.expires_at > now()+interval '71 hours' and sub.expires_at <= now()+interval '73 hours'
  on conflict(dedupe_key) do nothing;
  get diagnostics n = row_count;

  insert into public.whatsapp_notifications(subscriber_id,phone,type,scheduled_at,dedupe_key)
  select s.id,s.phone,'EXPIRY_1_DAY',now(),'1day:'||s.id::text||':'||extract(epoch from sub.expires_at)::bigint::text
  from public.subscriptions sub join public.subscribers s on s.id=sub.subscriber_id
  where sub.status='ACTIVE' and sub.expires_at > now()+interval '23 hours' and sub.expires_at <= now()+interval '25 hours'
  on conflict(dedupe_key) do nothing;
  return n;
end;
$$;
revoke all on function private.queue_expiry_reminders() from public, anon, authenticated;

alter table public.profiles enable row level security;
alter table public.user_invites enable row level security;
alter table public.packages enable row level security;
alter table public.subscribers enable row level security;
alter table public.subscriptions enable row level security;
alter table public.payments enable row level security;
alter table public.routers enable row level security;
alter table public.router_commands enable row level security;
alter table public.whatsapp_notifications enable row level security;
alter table public.speed_history enable row level security;
alter table public.audit_logs enable row level security;
alter table public.settings enable row level security;

create policy profiles_read on public.profiles for select to authenticated
using (id=auth.uid() or private.current_role() in ('OWNER','MANAGER'));
create policy invites_owner_all on public.user_invites for all to authenticated
using (private.current_role()='OWNER') with check (private.current_role()='OWNER');
create policy packages_read on public.packages for select to authenticated
using (private.current_role() is not null);
create policy subscribers_read on public.subscribers for select to authenticated
using (private.current_role() is not null);
create policy subscriptions_read on public.subscriptions for select to authenticated
using (private.current_role() is not null);
create policy payments_read on public.payments for select to authenticated
using (private.current_role() is not null);
create policy routers_read on public.routers for select to authenticated
using (private.current_role() is not null);
create policy commands_read on public.router_commands for select to authenticated
using (private.current_role() is not null);
create policy whatsapp_read on public.whatsapp_notifications for select to authenticated
using (private.current_role() is not null);
create policy speed_history_read on public.speed_history for select to authenticated
using (private.current_role() is not null);
create policy audit_read on public.audit_logs for select to authenticated
using (private.current_role() is not null);
create policy settings_read on public.settings for select to authenticated
using (private.current_role() is not null);

grant select on public.profiles, public.packages, public.subscribers, public.subscriptions,
  public.payments, public.routers, public.router_commands, public.whatsapp_notifications,
  public.speed_history, public.audit_logs, public.settings to authenticated;
grant select,insert,update,delete on public.user_invites to authenticated;

create index if not exists audit_logs_actor_user_idx on public.audit_logs(actor_user_id);
create index if not exists audit_logs_subscriber_idx on public.audit_logs(subscriber_id);
create index if not exists payments_package_idx on public.payments(package_id);
create index if not exists payments_staff_idx on public.payments(staff_user_id);
create index if not exists router_commands_router_idx on public.router_commands(router_id);
create index if not exists router_commands_subscriber_idx on public.router_commands(subscriber_id);
create index if not exists settings_updated_by_idx on public.settings(updated_by);
create index if not exists speed_history_changed_by_idx on public.speed_history(changed_by);
create index if not exists speed_history_subscriber_idx on public.speed_history(subscriber_id);
create index if not exists subscribers_package_idx on public.subscribers(package_id);
create index if not exists subscriptions_package_idx on public.subscriptions(package_id);
create index if not exists user_invites_created_by_idx on public.user_invites(created_by);
create index if not exists whatsapp_subscriber_idx on public.whatsapp_notifications(subscriber_id);

drop policy if exists profiles_read on public.profiles;
create policy profiles_read on public.profiles for select to authenticated
using (id=(select auth.uid()) or private.current_role() in ('OWNER','MANAGER'));

alter table private.bootstrap_config enable row level security;
alter table private.subscriber_secrets enable row level security;

revoke all on private.bootstrap_config from anon, authenticated, public;
revoke all on private.subscriber_secrets from anon, authenticated, public;

comment on table private.bootstrap_config is 'Server-side bootstrap state. No direct client access.';
comment on table private.subscriber_secrets is 'Sensitive PPPoE credentials. Access only through vetted SECURITY DEFINER functions.';

alter table public.subscribers
  add column if not exists archived_at timestamptz;

create index if not exists subscribers_archived_at_idx
  on public.subscribers (archived_at);

create or replace function public.update_subscriber_details(
  p_subscriber_id uuid,
  p_full_name text,
  p_phone text,
  p_username text,
  p_notes text default null
)
returns void
language plpgsql
security definer
set search_path = ''
as $function$
declare
  old_row public.subscribers%rowtype;
  rid uuid;
  stamp bigint;
begin
  perform private.require_roles(array['OWNER'::public.app_role,'MANAGER'::public.app_role]);

  select * into old_row
  from public.subscribers
  where id = p_subscriber_id
  for update;

  if old_row.id is null then
    raise exception 'Subscriber not found';
  end if;

  if old_row.archived_at is not null then
    raise exception 'Archived subscriber cannot be edited';
  end if;

  if trim(coalesce(p_full_name,'')) = '' then
    raise exception 'Full name is required';
  end if;

  if trim(coalesce(p_phone,'')) = '' then
    raise exception 'Phone is required';
  end if;

  if trim(coalesce(p_username,'')) = '' then
    raise exception 'PPPoE username is required';
  end if;

  update public.subscribers
  set full_name = trim(p_full_name),
      phone = trim(p_phone),
      pppoe_username = trim(p_username),
      notes = nullif(trim(coalesce(p_notes,'')), ''),
      updated_at = now()
  where id = p_subscriber_id;

  if old_row.pppoe_username is distinct from trim(p_username) then
    select id into rid from public.routers order by created_at limit 1;
    stamp := extract(epoch from clock_timestamp()*1000)::bigint;

    insert into public.router_commands(
      router_id, subscriber_id, type, payload, idempotency_key
    )
    values(
      rid,
      p_subscriber_id,
      'UPDATE_PPPOE',
      jsonb_build_object(
        'old_username', old_row.pppoe_username,
        'username', trim(p_username)
      ),
      'profile:update:'||p_subscriber_id::text||':'||stamp::text
    );
  end if;

  insert into public.audit_logs(
    actor_user_id, action, entity_type, entity_id, subscriber_id, old_values, new_values
  )
  values(
    auth.uid(),
    'SUBSCRIBER_UPDATED',
    'subscriber',
    p_subscriber_id,
    p_subscriber_id,
    jsonb_build_object(
      'full_name', old_row.full_name,
      'phone', old_row.phone,
      'pppoe_username', old_row.pppoe_username,
      'notes', old_row.notes
    ),
    jsonb_build_object(
      'full_name', trim(p_full_name),
      'phone', trim(p_phone),
      'pppoe_username', trim(p_username),
      'notes', nullif(trim(coalesce(p_notes,'')), '')
    )
  );
end;
$function$;

revoke all on function public.update_subscriber_details(uuid,text,text,text,text) from public, anon;
grant execute on function public.update_subscriber_details(uuid,text,text,text,text) to authenticated;

create or replace function public.archive_subscriber(
  p_subscriber_id uuid
)
returns void
language plpgsql
security definer
set search_path = ''
as $function$
declare
  sub public.subscribers%rowtype;
  rid uuid;
  stamp bigint;
begin
  perform private.require_roles(array['OWNER'::public.app_role,'MANAGER'::public.app_role]);

  select * into sub
  from public.subscribers
  where id = p_subscriber_id
  for update;

  if sub.id is null then
    raise exception 'Subscriber not found';
  end if;

  if sub.archived_at is not null then
    return;
  end if;

  update public.subscribers
  set archived_at = now(),
      status = 'SUSPENDED',
      is_online = false,
      updated_at = now()
  where id = p_subscriber_id;

  update public.subscriptions
  set status = 'SUSPENDED',
      updated_at = now()
  where subscriber_id = p_subscriber_id;

  select id into rid from public.routers order by created_at limit 1;
  stamp := extract(epoch from clock_timestamp()*1000)::bigint;

  insert into public.router_commands(router_id,subscriber_id,type,payload,idempotency_key)
  values
    (rid,p_subscriber_id,'DISABLE_PPPOE','{}'::jsonb,'archive:disable:'||p_subscriber_id::text||':'||stamp::text),
    (rid,p_subscriber_id,'DISCONNECT_SESSION','{}'::jsonb,'archive:disconnect:'||p_subscriber_id::text||':'||stamp::text),
    (rid,p_subscriber_id,'REMOVE_EXPIRY','{}'::jsonb,'archive:expiry:'||p_subscriber_id::text||':'||stamp::text)
  on conflict (idempotency_key) do nothing;

  insert into public.audit_logs(
    actor_user_id, action, entity_type, entity_id, subscriber_id, old_values, new_values
  )
  values(
    auth.uid(),
    'SUBSCRIBER_ARCHIVED',
    'subscriber',
    p_subscriber_id,
    p_subscriber_id,
    jsonb_build_object('status',sub.status,'archived_at',sub.archived_at),
    jsonb_build_object('status','SUSPENDED','archived_at',now())
  );
end;
$function$;

revoke all on function public.archive_subscriber(uuid) from public, anon;
grant execute on function public.archive_subscriber(uuid) to authenticated;

alter table public.profiles
  add column if not exists username text;

create unique index if not exists profiles_username_unique_idx
  on public.profiles (lower(username))
  where username is not null;

alter table public.user_invites
  add column if not exists username text;

create unique index if not exists user_invites_username_pending_idx
  on public.user_invites (lower(username))
  where username is not null and used_at is null;

create table if not exists public.auth_login_attempts (
  id bigint generated by default as identity primary key,
  username text not null,
  ip_hash text not null,
  success boolean not null default false,
  created_at timestamptz not null default now()
);

alter table public.auth_login_attempts enable row level security;
revoke all on table public.auth_login_attempts from public, anon, authenticated;
revoke all on sequence public.auth_login_attempts_id_seq from public, anon, authenticated;

create index if not exists auth_login_attempts_user_ip_time_idx
  on public.auth_login_attempts (lower(username), ip_hash, created_at desc);

create index if not exists auth_login_attempts_user_time_idx
  on public.auth_login_attempts (lower(username), created_at desc);

create or replace function private.handle_new_user()
returns trigger
language plpgsql
security definer
set search_path = ''
as $function$
declare
  cfg private.bootstrap_config%rowtype;
  invite public.user_invites%rowtype;
  chosen_role public.app_role;
  supplied_token text;
  supplied_username text;
begin
  select * into cfg from private.bootstrap_config where singleton = true for update;
  supplied_username := lower(trim(coalesce(new.raw_user_meta_data->>'username','')));

  if supplied_username <> '' and supplied_username !~ '^[a-z0-9._-]{3,32}$' then
    raise exception 'Invalid username';
  end if;

  if not cfg.owner_claimed then
    supplied_token := coalesce(new.raw_user_meta_data->>'setup_token','');
    if cfg.initial_owner_token_hash is null
       or extensions.crypt(supplied_token, cfg.initial_owner_token_hash) <> cfg.initial_owner_token_hash then
      raise exception 'Invalid initial setup token';
    end if;
    chosen_role := 'OWNER';
    update private.bootstrap_config
      set owner_claimed = true, initial_owner_token_hash = null
      where singleton = true;
  else
    select * into invite
      from public.user_invites
      where lower(email) = lower(new.email) and used_at is null
      order by created_at desc limit 1
      for update;

    if invite.id is null then
      raise exception 'This account has not been authorized';
    end if;

    chosen_role := invite.role;

    if supplied_username = '' then
      supplied_username := lower(trim(coalesce(invite.username,'')));
    end if;

    update public.user_invites set used_at = now() where id = invite.id;
  end if;

  if supplied_username <> '' and exists (
    select 1 from public.profiles where lower(username)=supplied_username
  ) then
    raise exception 'Username already exists';
  end if;

  insert into public.profiles(id,email,full_name,role,username)
  values (
    new.id,
    new.email,
    new.raw_user_meta_data->>'full_name',
    chosen_role,
    nullif(supplied_username,'')
  );

  return new;
end;
$function$;

create or replace function public.set_my_username(p_username text)
returns void
language plpgsql
security definer
set search_path = ''
as $function$
declare
  u text := lower(trim(coalesce(p_username,'')));
begin
  if auth.uid() is null then
    raise exception 'Authentication required';
  end if;

  if u !~ '^[a-z0-9._-]{3,32}$' then
    raise exception 'Username must be 3-32 chars using a-z, 0-9, dot, dash or underscore';
  end if;

  if exists (
    select 1 from public.profiles
    where lower(username)=u and id<>auth.uid()
  ) then
    raise exception 'Username already exists';
  end if;

  update public.profiles
  set username=u, updated_at=now()
  where id=auth.uid();
end;
$function$;

revoke all on function public.set_my_username(text) from public, anon;
grant execute on function public.set_my_username(text) to authenticated;

create or replace function public.resolve_login_email(p_username text)
returns text
language plpgsql
security definer
set search_path = ''
as $function$
declare
  u text := lower(trim(coalesce(p_username,'')));
  result_email text;
begin
  if u !~ '^[a-z0-9._-]{3,32}$' then
    return null;
  end if;

  select email into result_email
  from public.profiles
  where lower(username)=u
  limit 1;

  return result_email;
end;
$function$;

revoke all on function public.resolve_login_email(text) from public;
grant execute on function public.resolve_login_email(text) to anon, authenticated;
-- No scheduled activity or queued work should exist after this foundation.
do $isp_guard$
begin
  if exists (select 1 from public.subscribers)
     or exists (select 1 from public.router_commands)
     or exists (select 1 from private.bootstrap_config) then
       raise exception 'Unexpected seed row';
  end if;
end
$isp_guard$;
commit;
notify pgrst, 'reload schema';

select 'ISP_EMPTY_SCHEMA_READY' as result;
