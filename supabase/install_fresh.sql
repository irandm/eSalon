-- Fresh installation only. Do not run on an existing e Salon schema.
begin;
do $$ begin if to_regclass('public.organizations') is not null then raise exception 'Existing e Salon schema'; end if; end $$;
-- 0001_initial.sql

create extension if not exists btree_gist;
create type public.app_role as enum ('super_admin','venue_owner','event_manager','checkin_operator','customer');
create table public.users (id uuid primary key references auth.users on delete cascade, full_name text not null default '', is_super_admin boolean not null default false, created_at timestamptz not null default now());
create table public.organizations (id uuid primary key default gen_random_uuid(), name text not null check (length(name) between 2 and 120), created_at timestamptz not null default now());
create table public.organization_members (organization_id uuid references public.organizations on delete cascade, user_id uuid references public.users on delete cascade, role public.app_role not null default 'customer', primary key(organization_id,user_id), check(role <> 'super_admin'));
create table public.venues (id uuid primary key default gen_random_uuid(), organization_id uuid not null references public.organizations, name text not null check(length(name) between 2 and 120), address text not null default '', capacity integer not null check(capacity between 1 and 100000), price bigint not null default 0 check(price between 0 and 1000000000000), facilities text[] not null default '{}', images text[] not null default '{}', active boolean not null default true, created_at timestamptz not null default now(), unique(organization_id,id));
create table public.venue_availability (id uuid primary key default gen_random_uuid(), organization_id uuid not null, venue_id uuid not null, starts_at timestamptz not null, ends_at timestamptz not null, label text not null default '', foreign key(organization_id,venue_id) references public.venues(organization_id,id), check(ends_at>starts_at));
create table public.events (id uuid primary key default gen_random_uuid(), organization_id uuid not null, venue_id uuid not null, title text not null, description text not null default '', starts_at timestamptz not null, ends_at timestamptz not null, capacity integer not null check(capacity>0), status text not null default 'draft' check(status in ('draft','published','cancelled')), created_at timestamptz not null default now(), foreign key(organization_id,venue_id) references public.venues(organization_id,id), unique(organization_id,id), check(ends_at>starts_at));
create table public.bookings (id uuid primary key default gen_random_uuid(), organization_id uuid not null, venue_id uuid not null, customer_id uuid not null references public.users, event_id uuid, starts_at timestamptz not null, ends_at timestamptz not null, status text not null default 'pending' check(status in ('pending','confirmed','cancelled')), created_at timestamptz not null default now(), foreign key(organization_id,venue_id) references public.venues(organization_id,id), foreign key(organization_id,event_id) references public.events(organization_id,id), unique(organization_id,id), check(ends_at>starts_at), exclude using gist (venue_id with =, tstzrange(starts_at,ends_at,'[)') with &&) where (status in ('pending','confirmed')));
create table public.ticket_types (id uuid primary key default gen_random_uuid(), organization_id uuid not null, event_id uuid not null, name text not null, kind text not null check(kind in ('free','paid','vip')), price bigint not null check(price>=0), capacity integer not null check(capacity>0), foreign key(organization_id,event_id) references public.events(organization_id,id), unique(organization_id,event_id,id), check(kind<>'free' or price=0));
create table public.tickets (id uuid primary key default gen_random_uuid(), organization_id uuid not null, event_id uuid not null, ticket_type_id uuid not null, customer_id uuid not null references public.users, qr_token uuid not null unique default gen_random_uuid(), status text not null default 'reserved' check(status in ('reserved','issued','cancelled')), created_at timestamptz not null default now(), foreign key(organization_id,event_id,ticket_type_id) references public.ticket_types(organization_id,event_id,id), unique(organization_id,id));
create table public.payments (id uuid primary key default gen_random_uuid(), organization_id uuid not null references public.organizations, booking_id uuid, customer_id uuid not null references public.users, amount bigint not null check(amount>0), currency text not null default 'IRR' check(currency='IRR'), provider text not null, provider_reference text unique, idempotency_key uuid not null unique, status text not null default 'pending' check(status in ('pending','verified','failed','refunded')), verified_at timestamptz, created_at timestamptz not null default now(), foreign key(organization_id,booking_id) references public.bookings(organization_id,id));
create table public.attendance (id uuid primary key default gen_random_uuid(), organization_id uuid not null, ticket_id uuid not null unique, operator_id uuid not null references public.users, checked_in_at timestamptz not null default now(), foreign key(organization_id,ticket_id) references public.tickets(organization_id,id));
create table public.certificates (id uuid primary key default gen_random_uuid(), organization_id uuid not null, ticket_id uuid not null unique, verification_code uuid not null unique default gen_random_uuid(), issued_at timestamptz not null default now(), foreign key(organization_id,ticket_id) references public.tickets(organization_id,id));
create function public.has_role(org uuid, allowed public.app_role[]) returns boolean language sql stable security definer set search_path = '' as $$ select exists(select 1 from public.users where id=auth.uid() and is_super_admin) or exists(select 1 from public.organization_members where organization_id=org and user_id=auth.uid() and role=any(allowed)); $$;
create function public.handle_new_user() returns trigger language plpgsql security definer set search_path = '' as $$ begin insert into public.users(id,full_name) values(new.id,coalesce(new.raw_user_meta_data->>'full_name','')); return new; end; $$;
create trigger on_auth_user_created after insert on auth.users for each row execute function public.handle_new_user();
create function public.create_organization(org_name text) returns uuid language plpgsql security definer set search_path = '' as $$ declare org uuid; begin if auth.uid() is null then raise exception 'Unauthenticated'; end if; insert into public.organizations(name) values(trim(org_name)) returning id into org; insert into public.organization_members values(org,auth.uid(),'venue_owner'); return org; end; $$;
-- Availability and bookings lock the same venue row to serialize overlapping writes.
create function public.guard_venue_schedule() returns trigger language plpgsql security definer set search_path = '' as $$ begin
 perform 1 from public.venues where id=new.venue_id for update;
 if TG_TABLE_NAME='bookings' then
   if new.status in ('pending','confirmed') then
     if exists(select 1 from public.venue_availability a where a.venue_id=new.venue_id and tstzrange(a.starts_at,a.ends_at,'[)') && tstzrange(new.starts_at,new.ends_at,'[)')) then raise exception 'Venue unavailable' using errcode='23P01'; end if;
   end if;
 elsif TG_TABLE_NAME='venue_availability' then
   if exists(select 1 from public.bookings b where b.venue_id=new.venue_id and b.status in ('pending','confirmed') and tstzrange(b.starts_at,b.ends_at,'[)') && tstzrange(new.starts_at,new.ends_at,'[)')) then raise exception 'Existing booking overlaps' using errcode='23P01'; end if;
 end if; return new; end; $$;
create trigger booking_schedule before insert or update on public.bookings for each row execute function public.guard_venue_schedule();
create trigger availability_schedule before insert or update on public.venue_availability for each row execute function public.guard_venue_schedule();
create function public.check_in(token uuid) returns uuid language plpgsql security definer set search_path = '' as $$ declare t public.tickets; result uuid; begin
 select * into t from public.tickets where qr_token=token for update;
 if t.id is null or t.status<>'issued' then raise exception 'Invalid ticket'; end if;
 if not public.has_role(t.organization_id,array['venue_owner','event_manager','checkin_operator']::public.app_role[]) then raise exception 'Forbidden'; end if;
 insert into public.attendance(organization_id,ticket_id,operator_id) values(t.organization_id,t.id,auth.uid()) returning id into result; return result; end; $$;
alter table public.users enable row level security;
alter table public.organizations enable row level security;
alter table public.organization_members enable row level security;
create policy own_profile on public.users for select to authenticated using(id=auth.uid());
create policy read_organizations on public.organizations for select to authenticated using(public.has_role(id,enum_range(null::public.app_role)));
create policy read_memberships on public.organization_members for select to authenticated using(user_id=auth.uid());
do $$ declare t text; begin foreach t in array array['venues','venue_availability','events','bookings','ticket_types','tickets','payments','attendance','certificates'] loop
 execute format('alter table public.%I enable row level security',t);
 execute format('create policy staff_read on public.%I for select to authenticated using(public.has_role(organization_id, array[''venue_owner'',''event_manager'']::public.app_role[]))',t);
 execute format('create index on public.%I(organization_id)',t);
 end loop; end $$;
create policy operator_venues on public.venues for select to authenticated using(public.has_role(organization_id,array['checkin_operator']::public.app_role[]));
create policy operator_events on public.events for select to authenticated using(public.has_role(organization_id,array['checkin_operator']::public.app_role[]));
create policy operator_tickets on public.tickets for select to authenticated using(public.has_role(organization_id,array['checkin_operator']::public.app_role[]));
create policy operator_attendance on public.attendance for select to authenticated using(public.has_role(organization_id,array['checkin_operator']::public.app_role[]));
create policy venues_manage on public.venues for all to authenticated using(public.has_role(organization_id,array['venue_owner']::public.app_role[])) with check(public.has_role(organization_id,array['venue_owner']::public.app_role[]));
create policy availability_manage on public.venue_availability for all to authenticated using(public.has_role(organization_id,array['venue_owner']::public.app_role[])) with check(public.has_role(organization_id,array['venue_owner']::public.app_role[]));
create policy events_manage on public.events for all to authenticated using(public.has_role(organization_id,array['venue_owner','event_manager']::public.app_role[])) with check(public.has_role(organization_id,array['venue_owner','event_manager']::public.app_role[]));
create policy bookings_read_own on public.bookings for select to authenticated using(customer_id=auth.uid());
create policy tickets_read_own on public.tickets for select to authenticated using(customer_id=auth.uid());
create policy payments_read_own on public.payments for select to authenticated using(customer_id=auth.uid());
-- Financial, membership, ticket issuance, booking, and certificate writes are denied to clients.
-- Future trusted gateway/booking services must transact with the service role.
revoke all on all tables in schema public from anon;
revoke all on function public.has_role(uuid,public.app_role[]), public.create_organization(text), public.check_in(uuid) from public;
grant execute on function public.has_role(uuid,public.app_role[]), public.create_organization(text), public.check_in(uuid) to authenticated;
grant select on all tables in schema public to authenticated;
grant insert,update,delete on public.venues,public.venue_availability,public.events to authenticated;
create index events_starts_at on public.events(organization_id,starts_at);
create index payments_created_at on public.payments(organization_id,created_at);
create index availability_venue on public.venue_availability(venue_id,starts_at);


-- 0002_repair.sql
-- e Salon: safe repair for a partially-applied 0002_persistence migration.
-- Run this after 0001_initial.sql when 0002_persistence.sql reports that
-- updated_at or another 0002 object already exists. It does not delete data.


insert into public.users(id, full_name)
select id, left(coalesce(raw_user_meta_data->>'full_name',''),100)
from auth.users
on conflict(id) do nothing;

create index if not exists organization_members_user_id_idx
  on public.organization_members(user_id,organization_id);

alter table public.venues
  add column if not exists updated_at timestamptz;
update public.venues set updated_at=clock_timestamp() where updated_at is null;
alter table public.venues alter column updated_at set default clock_timestamp();
alter table public.venues alter column updated_at set not null;

create or replace function public.guard_tenant_identity() returns trigger
language plpgsql set search_path='' as $$
begin
  if new.organization_id is distinct from old.organization_id
     or new.id is distinct from old.id then
    raise exception 'Tenant and record identity cannot change' using errcode='42501';
  end if;
  return new;
end;
$$;

do $$ declare t text; begin
  foreach t in array array['venues','venue_availability','events','bookings','ticket_types','tickets','payments','attendance','certificates'] loop
    execute format('drop trigger if exists immutable_tenant on public.%I',t);
    execute format('create trigger immutable_tenant before update on public.%I for each row execute function public.guard_tenant_identity()',t);
  end loop;
end $$;

create or replace function public.touch_venue() returns trigger
language plpgsql set search_path='' as $$
begin new.updated_at=clock_timestamp(); return new; end;
$$;
drop trigger if exists venue_updated_at on public.venues;
create trigger venue_updated_at before update on public.venues
for each row execute function public.touch_venue();

create or replace function public.guard_venue_schedule() returns trigger
language plpgsql security definer set search_path='' as $$
declare client_role text := current_setting('role',true);
begin
  if client_role not in ('service_role','none') then
    if TG_TABLE_NAME='bookings' or not public.has_role(new.organization_id,array['venue_owner']::public.app_role[]) then
      raise exception 'Forbidden' using errcode='42501';
    end if;
  end if;
  perform 1 from public.venues
    where id=new.venue_id and organization_id=new.organization_id for update;
  if not found then
    raise exception 'Invalid venue for organization' using errcode='42501';
  end if;
  if TG_TABLE_NAME='bookings' then
    if new.status in ('pending','confirmed') and exists(
      select 1 from public.venue_availability a
      where a.venue_id=new.venue_id
        and tstzrange(a.starts_at,a.ends_at,'[)') && tstzrange(new.starts_at,new.ends_at,'[)')
    ) then raise exception 'Venue unavailable' using errcode='23P01'; end if;
  else
    if exists(
      select 1 from public.bookings b
      where b.venue_id=new.venue_id and b.status in ('pending','confirmed')
        and tstzrange(b.starts_at,b.ends_at,'[)') && tstzrange(new.starts_at,new.ends_at,'[)')
    ) or exists(
      select 1 from public.venue_availability a
      where a.venue_id=new.venue_id and a.id<>new.id
        and tstzrange(a.starts_at,a.ends_at,'[)') && tstzrange(new.starts_at,new.ends_at,'[)')
    ) then raise exception 'Schedule overlaps' using errcode='23P01'; end if;
  end if;
  return new;
end;
$$;
drop trigger if exists booking_schedule on public.bookings;
create trigger booking_schedule before insert or update on public.bookings
for each row execute function public.guard_venue_schedule();
drop trigger if exists availability_schedule on public.venue_availability;
create trigger availability_schedule before insert or update on public.venue_availability
for each row execute function public.guard_venue_schedule();

do $$ declare t text; begin
  foreach t in array array['users','organizations','organization_members','venues','venue_availability','events','bookings','ticket_types','tickets','payments','attendance','certificates'] loop
    execute format('revoke all on public.%I from anon, authenticated',t);
    execute format('grant select on public.%I to authenticated',t);
  end loop;
end $$;
grant insert,update,delete on public.venues,public.venue_availability,public.events to authenticated;

create or replace function public.dashboard_metrics(org uuid) returns jsonb
language plpgsql stable security invoker set search_path='' as $$
declare result jsonb;
  first_month timestamp := date_trunc('month',now() at time zone 'Asia/Tehran')-interval '11 months';
begin
  if auth.uid() is null or not public.has_role(org,enum_range(null::public.app_role)) then
    raise exception 'Forbidden' using errcode='42501';
  end if;
  with months as (
    select generate_series(first_month,first_month+interval '11 months',interval '1 month') as month
  ), monthly as (
    select m.month,coalesce(sum(p.amount),0)/10.0 as amount
    from months m left join public.payments p on p.organization_id=org and p.status='verified'
      and p.created_at >= m.month at time zone 'Asia/Tehran'
      and p.created_at < (m.month+interval '1 month') at time zone 'Asia/Tehran'
    group by m.month
  )
  select jsonb_build_object(
    'events',(select count(*) from public.events where organization_id=org),
    'bookings',(select count(*) from public.bookings where organization_id=org and status<>'cancelled'),
    'revenue',(select coalesce(sum(amount),0)/10.0 from public.payments where organization_id=org and status='verified'),
    'attendance',(select count(*) from public.attendance where organization_id=org),
    'issuedTickets',(select count(*) from public.tickets where organization_id=org and status='issued'),
    'series',(select jsonb_agg(amount order by month) from monthly),
    'seriesMonths',(select jsonb_agg(to_char(month,'YYYY-MM-DD') order by month) from monthly)
  ) into result;
  return result;
end;
$$;

revoke all on function public.dashboard_metrics(uuid),public.guard_tenant_identity(),
  public.touch_venue(),public.guard_venue_schedule(),public.handle_new_user()
  from public,anon,authenticated;
grant execute on function public.dashboard_metrics(uuid) to authenticated;


-- 0003_event_ticketing.sql
-- e Salon: event operations, ticket ordering and attendance hardening.
-- Run after 0001_initial.sql and 0002_persistence.sql (or 0002_repair.sql).


create index if not exists ticket_types_event_idx
  on public.ticket_types(organization_id,event_id);
alter table public.tickets add column if not exists payment_id uuid;
do $$ begin
  if not exists (select 1 from pg_constraint where conname='tickets_payment_id_fkey') then
    alter table public.tickets add constraint tickets_payment_id_fkey
      foreign key(payment_id) references public.payments(id);
  end if;
end $$;
create index if not exists tickets_payment_id_idx on public.tickets(payment_id);
create index if not exists tickets_event_status_idx
  on public.tickets(organization_id,event_id,status);
create index if not exists attendance_checked_in_idx
  on public.attendance(organization_id,checked_in_at desc);

drop policy if exists published_events_read on public.events;
create policy published_events_read on public.events
  for select to authenticated
  using (status='published');

drop policy if exists published_ticket_types_read on public.ticket_types;
create policy published_ticket_types_read on public.ticket_types
  for select to authenticated
  using (exists(
    select 1 from public.events e
    where e.id=event_id and e.organization_id=organization_id and e.status='published'
  ));

create or replace function public.create_ticket_type(
  p_event_id uuid,
  p_name text,
  p_kind text,
  p_price bigint,
  p_capacity integer
) returns uuid
language plpgsql security definer set search_path='' as $$
declare event_org uuid; event_capacity integer; used_capacity integer; result uuid;
begin
  if auth.uid() is null then raise exception 'Unauthenticated' using errcode='42501'; end if;
  if length(trim(p_name)) not between 2 and 100 or p_capacity < 1 or p_price < 0
     or p_kind not in ('free','paid','vip')
     or (p_kind='free' and p_price<>0) then
    raise exception 'Invalid ticket type' using errcode='22023';
  end if;
  select e.organization_id,e.capacity into event_org,event_capacity
  from public.events e where e.id=p_event_id and e.status<>'cancelled' for update;
  if event_org is null then raise exception 'Event not found' using errcode='23503'; end if;
  if not public.has_role(event_org,array['venue_owner','event_manager']::public.app_role[]) then
    raise exception 'Forbidden' using errcode='42501';
  end if;
  select coalesce(sum(t.capacity),0) into used_capacity
  from public.ticket_types t where t.event_id=p_event_id;
  if used_capacity+p_capacity > event_capacity then
    raise exception 'Ticket capacity exceeds event capacity' using errcode='22023';
  end if;
  insert into public.ticket_types(organization_id,event_id,name,kind,price,capacity)
  values(event_org,p_event_id,trim(p_name),p_kind,p_price,p_capacity)
  returning id into result;
  return result;
end;
$$;

create or replace function public.delete_ticket_type(p_ticket_type_id uuid)
returns boolean language plpgsql security definer set search_path='' as $$
declare event_org uuid; has_tickets boolean;
begin
  select organization_id into event_org from public.ticket_types where id=p_ticket_type_id for update;
  if event_org is null then raise exception 'Ticket type not found' using errcode='23503'; end if;
  if not public.has_role(event_org,array['venue_owner','event_manager']::public.app_role[]) then
    raise exception 'Forbidden' using errcode='42501';
  end if;
  select exists(select 1 from public.tickets where ticket_type_id=p_ticket_type_id and status<>'cancelled') into has_tickets;
  if has_tickets then raise exception 'Ticket type has issued or reserved tickets' using errcode='23514'; end if;
  delete from public.ticket_types where id=p_ticket_type_id;
  return true;
end;
$$;

create or replace function public.purchase_tickets(
  p_event_id uuid,
  p_ticket_type_id uuid,
  p_quantity integer,
  p_idempotency_key uuid
) returns jsonb
language plpgsql security definer set search_path='' as $$
declare event_org uuid; event_title text; kind text; price bigint; type_capacity integer;
  sold_count integer; payment_id uuid; ticket_rows jsonb; order_status text;
begin
  if auth.uid() is null then raise exception 'Unauthenticated' using errcode='42501'; end if;
  if p_quantity < 1 or p_quantity > 10 then raise exception 'Quantity must be between 1 and 10' using errcode='22023'; end if;
  select e.organization_id,e.title into event_org,event_title
  from public.events e where e.id=p_event_id and e.status='published' for update;
  if event_org is null then raise exception 'Published event not found' using errcode='23503'; end if;
  select t.kind,t.price,t.capacity into kind,price,type_capacity
  from public.ticket_types t
  where t.id=p_ticket_type_id and t.event_id=p_event_id and t.organization_id=event_org
  for update;
  if kind is null then raise exception 'Ticket type not found' using errcode='23503'; end if;
  select count(*) into sold_count from public.tickets
  where ticket_type_id=p_ticket_type_id and status in ('reserved','issued');
  if sold_count+p_quantity > type_capacity then raise exception 'Not enough tickets' using errcode='23P01'; end if;
  if kind<>'free' then
    insert into public.payments(organization_id,customer_id,amount,provider,idempotency_key,status)
    values(event_org,auth.uid(),price*p_quantity,'pending_gateway',p_idempotency_key,'pending')
    on conflict(idempotency_key) do nothing
    returning id into payment_id;
    if payment_id is null then
      select id into payment_id from public.payments where idempotency_key=p_idempotency_key and customer_id=auth.uid();
      select coalesce(jsonb_agg(jsonb_build_object('id',id,'qr_token',qr_token,'status',status,'created_at',created_at)),'[]'::jsonb)
        into ticket_rows from public.tickets where payment_id=payment_id;
      return jsonb_build_object('eventId',p_event_id,'eventTitle',event_title,'quantity',p_quantity,
        'paymentId',payment_id,'status','awaiting_payment','tickets',ticket_rows);
    end if;
    order_status := 'awaiting_payment';
  else
    order_status := 'issued';
  end if;
  with inserted as (
    insert into public.tickets(organization_id,event_id,ticket_type_id,customer_id,payment_id,status)
    select event_org,p_event_id,p_ticket_type_id,auth.uid(),payment_id,case when kind='free' then 'issued' else 'reserved' end
    from generate_series(1,p_quantity)
    returning id,qr_token,status,created_at
  ) select coalesce(jsonb_agg(jsonb_build_object('id',id,'qr_token',qr_token,'status',status,'created_at',created_at)),'[]'::jsonb)
    into ticket_rows from inserted;
  return jsonb_build_object('eventId',p_event_id,'eventTitle',event_title,'quantity',p_quantity,
    'paymentId',payment_id,'status',order_status,'tickets',ticket_rows);
end;
$$;

-- Check-in is idempotent: rescanning a valid ticket returns its existing record.
create or replace function public.check_in(token uuid) returns uuid
language plpgsql security definer set search_path = '' as $$
declare t public.tickets; result uuid;
begin
  select * into t from public.tickets where qr_token=token for update;
  if t.id is null or t.status<>'issued' then raise exception 'Invalid ticket' using errcode='22023'; end if;
  if not public.has_role(t.organization_id,array['venue_owner','event_manager','checkin_operator']::public.app_role[]) then
    raise exception 'Forbidden' using errcode='42501';
  end if;
  select id into result from public.attendance where ticket_id=t.id;
  if result is not null then return result; end if;
  insert into public.attendance(organization_id,ticket_id,operator_id)
  values(t.organization_id,t.id,auth.uid())
  on conflict(ticket_id) do nothing returning id into result;
  if result is null then select id into result from public.attendance where ticket_id=t.id; end if;
  return result;
end;
$$;

revoke all on function public.create_ticket_type(uuid,text,text,bigint,integer),
  public.delete_ticket_type(uuid),public.purchase_tickets(uuid,uuid,integer,uuid),
  public.check_in(uuid) from public,anon,authenticated;
grant execute on function public.create_ticket_type(uuid,text,text,bigint,integer),
  public.delete_ticket_type(uuid),public.purchase_tickets(uuid,uuid,integer,uuid),
  public.check_in(uuid) to authenticated;


-- 0004_venue_rentals.sql
-- e Salon: complete venue rental with equipment inventory and timed allocation.
-- Run after 0003_event_ticketing.sql.


alter table public.bookings add column if not exists total_amount bigint not null default 0;
alter table public.bookings add column if not exists customer_note text not null default '';
alter table public.bookings add column if not exists approved_at timestamptz;
alter table public.bookings add column if not exists approved_by uuid references public.users;

create table if not exists public.venue_equipment (
  id uuid primary key default gen_random_uuid(),
  organization_id uuid not null,
  venue_id uuid not null,
  name text not null check(length(name) between 2 and 120),
  category text not null default 'عمومی' check(length(category) between 2 and 60),
  quantity integer not null check(quantity>=0),
  unit_price bigint not null default 0 check(unit_price>=0),
  details text not null default '',
  active boolean not null default true,
  created_at timestamptz not null default now(),
  foreign key(organization_id,venue_id) references public.venues(organization_id,id),
  unique(organization_id,id)
);

create table if not exists public.booking_equipment (
  organization_id uuid not null,
  booking_id uuid not null,
  equipment_id uuid not null,
  quantity integer not null check(quantity>0),
  unit_price bigint not null check(unit_price>=0),
  primary key(booking_id,equipment_id),
  foreign key(organization_id,booking_id) references public.bookings(organization_id,id) on delete cascade,
  foreign key(organization_id,equipment_id) references public.venue_equipment(organization_id,id)
);

create index if not exists venue_equipment_venue_idx on public.venue_equipment(organization_id,venue_id,active);
create index if not exists booking_equipment_equipment_idx on public.booking_equipment(organization_id,equipment_id);
create index if not exists bookings_status_venue_idx on public.bookings(organization_id,venue_id,status,starts_at);

alter table public.venue_equipment enable row level security;
alter table public.booking_equipment enable row level security;

drop policy if exists equipment_staff_read on public.venue_equipment;
create policy equipment_staff_read on public.venue_equipment for select to authenticated
  using(public.has_role(organization_id,array['venue_owner','event_manager','checkin_operator']::public.app_role[]));
drop policy if exists equipment_available_read on public.venue_equipment;
create policy equipment_available_read on public.venue_equipment for select to authenticated
  using(active and exists(select 1 from public.venues v where v.id=venue_id and v.organization_id=organization_id and v.active));
drop policy if exists booking_equipment_staff_read on public.booking_equipment;
create policy booking_equipment_staff_read on public.booking_equipment for select to authenticated
  using(public.has_role(organization_id,array['venue_owner','event_manager','checkin_operator']::public.app_role[])
    or exists(select 1 from public.bookings b where b.id=booking_id and b.organization_id=organization_id and b.customer_id=auth.uid()));

revoke all on public.venue_equipment,public.booking_equipment from anon,authenticated;
grant select on public.venue_equipment,public.booking_equipment to authenticated;

-- Booking writes are intentionally exposed through the RPCs below. The
-- original schedule trigger still validates every venue and overlap; this
-- transaction-local marker only lets those SECURITY DEFINER RPCs pass its
-- client-side write gate without opening direct table writes to customers.
create or replace function public.guard_venue_schedule() returns trigger
language plpgsql security definer set search_path='' as $$
declare
  client_role text := current_setting('role',true);
  rental_rpc boolean := coalesce(current_setting('e_salon.rental_rpc',true),'')='on';
begin
  if client_role not in ('service_role','none') and not rental_rpc then
    if TG_TABLE_NAME='bookings' or not public.has_role(new.organization_id,array['venue_owner']::public.app_role[]) then
      raise exception 'Forbidden' using errcode='42501';
    end if;
  end if;
  perform 1 from public.venues where id=new.venue_id and organization_id=new.organization_id for update;
  if not found then raise exception 'Invalid venue for organization' using errcode='42501'; end if;
  if TG_TABLE_NAME='bookings' then
    if new.status in ('pending','confirmed') and exists(
      select 1 from public.venue_availability a where a.venue_id=new.venue_id
      and tstzrange(a.starts_at,a.ends_at,'[)') && tstzrange(new.starts_at,new.ends_at,'[)')
    ) then raise exception 'Venue unavailable' using errcode='23P01'; end if;
  else
    if exists(select 1 from public.bookings b where b.venue_id=new.venue_id and b.status in ('pending','confirmed')
      and tstzrange(b.starts_at,b.ends_at,'[)') && tstzrange(new.starts_at,new.ends_at,'[)'))
    or exists(select 1 from public.venue_availability a where a.venue_id=new.venue_id and a.id<>new.id
      and tstzrange(a.starts_at,a.ends_at,'[)') && tstzrange(new.starts_at,new.ends_at,'[)'))
    then raise exception 'Schedule overlaps' using errcode='23P01'; end if;
  end if;
  return new;
end;
$$;

create or replace function public.save_venue_equipment(
  p_equipment_id uuid,
  p_venue_id uuid,
  p_name text,
  p_category text,
  p_quantity integer,
  p_unit_price bigint,
  p_details text,
  p_active boolean
) returns uuid language plpgsql security definer set search_path='' as $$
declare org uuid; result uuid;
begin
  if auth.uid() is null then raise exception 'Unauthenticated' using errcode='42501'; end if;
  if length(trim(p_name)) not between 2 and 120 or length(trim(p_category)) not between 2 and 60
     or p_quantity<0 or p_unit_price<0 then raise exception 'Invalid equipment' using errcode='22023'; end if;
  select organization_id into org from public.venues where id=p_venue_id for update;
  if org is null then raise exception 'Venue not found' using errcode='23503'; end if;
  if not public.has_role(org,array['venue_owner']::public.app_role[]) then
    raise exception 'Forbidden' using errcode='42501';
  end if;
  if p_equipment_id is null then
    insert into public.venue_equipment(organization_id,venue_id,name,category,quantity,unit_price,details,active)
    values(org,p_venue_id,trim(p_name),trim(p_category),p_quantity,p_unit_price,coalesce(trim(p_details),''),p_active)
    returning id into result;
  else
    update public.venue_equipment set name=trim(p_name),category=trim(p_category),quantity=p_quantity,
      unit_price=p_unit_price,details=coalesce(trim(p_details),''),active=p_active
    where id=p_equipment_id and organization_id=org and venue_id=p_venue_id
    returning id into result;
    if result is null then raise exception 'Equipment not found' using errcode='23503'; end if;
  end if;
  return result;
end;
$$;

create or replace function public.delete_venue_equipment(p_equipment_id uuid)
returns boolean language plpgsql security definer set search_path='' as $$
declare org uuid;
begin
  select organization_id into org from public.venue_equipment where id=p_equipment_id;
  if org is null then raise exception 'Equipment not found' using errcode='23503'; end if;
  if not public.has_role(org,array['venue_owner']::public.app_role[]) then raise exception 'Forbidden' using errcode='42501'; end if;
  update public.venue_equipment set active=false where id=p_equipment_id;
  return true;
end;
$$;

create or replace function public.create_venue_rental(
  p_venue_id uuid,
  p_event_id uuid,
  p_starts_at timestamptz,
  p_ends_at timestamptz,
  p_note text,
  p_equipment jsonb
) returns jsonb language plpgsql security definer set search_path='' as $$
declare org uuid; venue_price bigint; booking_id uuid; total bigint; req record;
  available integer; reserved integer; equip_name text; equip_price bigint;
begin
  if auth.uid() is null then raise exception 'Unauthenticated' using errcode='42501'; end if;
  perform set_config('e_salon.rental_rpc','on',true);
  if p_ends_at<=p_starts_at or p_ends_at-p_starts_at>interval '7 days' then raise exception 'Invalid rental time' using errcode='22023'; end if;
  if jsonb_typeof(coalesce(p_equipment,'[]'::jsonb))<>'array' then raise exception 'Invalid equipment selection' using errcode='22023'; end if;
  select v.organization_id,v.price into org,venue_price from public.venues v where v.id=p_venue_id and v.active for update;
  if org is null then raise exception 'Venue not found or inactive' using errcode='23503'; end if;
  if not public.has_role(org,enum_range(null::public.app_role)) then
    raise exception 'Forbidden' using errcode='42501';
  end if;
  if p_event_id is not null and not exists(select 1 from public.events e where e.id=p_event_id and e.organization_id=org and e.venue_id=p_venue_id) then
    raise exception 'Invalid event for venue' using errcode='23503';
  end if;
  if exists(select 1 from public.bookings b where b.venue_id=p_venue_id and b.status in ('pending','confirmed')
    and tstzrange(b.starts_at,b.ends_at,'[)') && tstzrange(p_starts_at,p_ends_at,'[)')) then
    raise exception 'Venue unavailable' using errcode='23P01';
  end if;
  total := venue_price;
  insert into public.bookings(organization_id,venue_id,event_id,customer_id,starts_at,ends_at,status,total_amount,customer_note)
  values(org,p_venue_id,p_event_id,auth.uid(),p_starts_at,p_ends_at,'pending',venue_price,coalesce(trim(p_note),''))
  returning id into booking_id;
  for req in select x.equipment_id, sum(x.quantity)::integer quantity
    from jsonb_to_recordset(coalesce(p_equipment,'[]'::jsonb)) as x(equipment_id uuid,quantity integer)
    group by x.equipment_id loop
    if req.quantity<1 then raise exception 'Invalid equipment quantity' using errcode='22023'; end if;
    select e.name,e.quantity,e.unit_price into equip_name,available,equip_price
      from public.venue_equipment e where e.id=req.equipment_id and e.organization_id=org and e.venue_id=p_venue_id and e.active for update;
    if equip_name is null then raise exception 'Equipment not found or inactive' using errcode='23503'; end if;
    select coalesce(sum(be.quantity),0) into reserved
      from public.booking_equipment be join public.bookings b on b.id=be.booking_id
      where be.equipment_id=req.equipment_id and b.status in ('pending','confirmed')
        and tstzrange(b.starts_at,b.ends_at,'[)') && tstzrange(p_starts_at,p_ends_at,'[)');
    if reserved+req.quantity>available then raise exception 'Equipment unavailable' using errcode='23P01'; end if;
    insert into public.booking_equipment(organization_id,booking_id,equipment_id,quantity,unit_price)
      values(org,booking_id,req.equipment_id,req.quantity,equip_price);
    total := total + (equip_price*req.quantity);
  end loop;
  update public.bookings set total_amount=total where id=booking_id;
  return jsonb_build_object('bookingId',booking_id,'status','pending','totalAmount',total);
end;
$$;

create or replace function public.change_booking_status(p_booking_id uuid,p_status text)
returns boolean language plpgsql security definer set search_path='' as $$
declare org uuid; owner_id uuid; current_status text;
begin
  perform set_config('e_salon.rental_rpc','on',true);
  select organization_id,customer_id,status into org,owner_id,current_status from public.bookings where id=p_booking_id for update;
  if org is null or p_status not in ('confirmed','cancelled') then raise exception 'Invalid booking' using errcode='22023'; end if;
  if owner_id=auth.uid() and p_status='cancelled' then
    update public.bookings set status='cancelled' where id=p_booking_id and status in ('pending','confirmed');
  elsif public.has_role(org,array['venue_owner','event_manager']::public.app_role[]) then
    if p_status='confirmed' and current_status='cancelled' then raise exception 'Cancelled booking cannot be confirmed' using errcode='22023'; end if;
    update public.bookings set status=p_status,approved_at=case when p_status='confirmed' then clock_timestamp() else approved_at end,
      approved_by=case when p_status='confirmed' then auth.uid() else approved_by end where id=p_booking_id;
  else
    raise exception 'Forbidden' using errcode='42501';
  end if;
  return true;
end;
$$;

revoke all on function public.save_venue_equipment(uuid,uuid,text,text,integer,bigint,text,boolean),
  public.delete_venue_equipment(uuid),public.create_venue_rental(uuid,uuid,timestamptz,timestamptz,text,jsonb),
  public.change_booking_status(uuid,text) from public,anon,authenticated;
grant execute on function public.save_venue_equipment(uuid,uuid,text,text,integer,bigint,text,boolean),
  public.delete_venue_equipment(uuid),public.create_venue_rental(uuid,uuid,timestamptz,timestamptz,text,jsonb),
  public.change_booking_status(uuid,text) to authenticated;


-- 0005_payment_checkout.sql
-- e Salon: payment intents, booking checkout and trusted verification webhook.
-- Run after 0004_venue_rentals.sql.


alter table public.payments add column if not exists metadata jsonb not null default '{}'::jsonb;
alter table public.payments add column if not exists verified_at timestamptz;
create index if not exists payments_booking_status_idx
  on public.payments(organization_id,booking_id,status,created_at desc);
create index if not exists payments_customer_created_idx
  on public.payments(organization_id,customer_id,created_at desc);

drop policy if exists payments_customer_read on public.payments;
create policy payments_customer_read on public.payments for select to authenticated
  using(customer_id=auth.uid());

-- Creates one idempotent payment intent for a venue rental. The gateway
-- adapter/Edge Function receives the returned payment id and amount, then
-- creates its checkout session without ever trusting a browser supplied amount.
create or replace function public.create_booking_payment(
  p_booking_id uuid,
  p_provider text default 'gateway'
) returns jsonb language plpgsql security definer set search_path='' as $$
declare booking_org uuid; booking_customer uuid; booking_amount bigint; booking_status text;
  existing public.payments; result public.payments;
begin
  if auth.uid() is null then raise exception 'Unauthenticated' using errcode='42501'; end if;
  select b.organization_id,b.customer_id,b.total_amount,b.status
    into booking_org,booking_customer,booking_amount,booking_status
    from public.bookings b where b.id=p_booking_id for update;
  if booking_org is null then raise exception 'Booking not found' using errcode='23503'; end if;
  if booking_customer<>auth.uid() and not public.has_role(booking_org,array['venue_owner','event_manager']::public.app_role[]) then
    raise exception 'Forbidden' using errcode='42501';
  end if;
  if booking_status='cancelled' then raise exception 'Cancelled booking' using errcode='22023'; end if;
  if coalesce(booking_amount,0)<=0 then raise exception 'Booking has no payable amount' using errcode='22023'; end if;
  select * into existing from public.payments p
    where p.booking_id=p_booking_id and p.status in ('pending','verified')
    order by p.created_at desc limit 1 for update;
  if existing.id is not null then
    return jsonb_build_object('paymentId',existing.id,'bookingId',p_booking_id,'amount',existing.amount,
      'status',existing.status,'provider',existing.provider,'providerReference',existing.provider_reference);
  end if;
  -- Venue and equipment prices are entered/displayed in تومان; the payment
  -- table and Iranian gateways use ریال, so convert exactly once here.
  insert into public.payments(organization_id,booking_id,customer_id,amount,provider,idempotency_key,status,metadata)
    values(booking_org,p_booking_id,booking_customer,booking_amount*10,coalesce(nullif(trim(p_provider),''),'gateway'),gen_random_uuid(),'pending','{}'::jsonb)
    returning * into result;
  return jsonb_build_object('paymentId',result.id,'bookingId',p_booking_id,'amount',result.amount,
    'status',result.status,'provider',result.provider,'providerReference',result.provider_reference);
end;
$$;

-- Called only by a trusted gateway webhook/Edge Function. It verifies the
-- server-side amount, is idempotent, and issues reserved paid tickets in the
-- same transaction after payment is confirmed.
create or replace function public.verify_payment_webhook(
  p_payment_id uuid,
  p_provider_reference text,
  p_amount bigint
) returns jsonb language plpgsql security definer set search_path='' as $$
declare payment_row public.payments; issued integer := 0;
begin
  if current_user not in ('service_role','postgres','supabase_admin') then
    raise exception 'Forbidden' using errcode='42501';
  end if;
  select * into payment_row from public.payments where id=p_payment_id for update;
  if payment_row.id is null then raise exception 'Payment not found' using errcode='23503'; end if;
  if p_amount<>payment_row.amount then raise exception 'Payment amount mismatch' using errcode='22023'; end if;
  if payment_row.status='verified' then
    return jsonb_build_object('paymentId',payment_row.id,'status','verified','issuedTickets',
      (select count(*) from public.tickets where payment_id=payment_row.id and status='issued'));
  end if;
  if payment_row.status in ('failed','refunded') then raise exception 'Payment is closed' using errcode='22023'; end if;
  update public.payments set status='verified',provider_reference=coalesce(nullif(trim(p_provider_reference),''),provider_reference),verified_at=clock_timestamp()
    where id=payment_row.id;
  update public.tickets set status='issued'
    where payment_id=payment_row.id and status='reserved';
  get diagnostics issued = row_count;
  return jsonb_build_object('paymentId',payment_row.id,'status','verified','issuedTickets',issued);
end;
$$;

revoke all on function public.create_booking_payment(uuid,text),
  public.verify_payment_webhook(uuid,text,bigint) from public,anon,authenticated;
grant execute on function public.create_booking_payment(uuid,text) to authenticated;
grant execute on function public.verify_payment_webhook(uuid,text,bigint) to service_role;


-- 0006_team_management.sql
-- e Salon: organization team management and server-side role administration.
-- Run after 0005_payment_checkout.sql.


alter table public.users add column if not exists email text not null default '';
update public.users u set email=coalesce(a.email,'')
from auth.users a where a.id=u.id and coalesce(u.email,'')='';

create or replace function public.handle_new_user() returns trigger
language plpgsql security definer set search_path='' as $$
begin
  insert into public.users(id,full_name,email)
  values(new.id,left(coalesce(new.raw_user_meta_data->>'full_name',''),100),coalesce(new.email,''))
  on conflict(id) do update set full_name=excluded.full_name,email=excluded.email;
  return new;
end;
$$;

drop policy if exists organization_staff_members_read on public.organization_members;
create policy organization_staff_members_read on public.organization_members for select to authenticated
  using(user_id=auth.uid() or public.has_role(organization_id,array['venue_owner']::public.app_role[]));
drop policy if exists organization_staff_profiles_read on public.users;
create policy organization_staff_profiles_read on public.users for select to authenticated
  using(id=auth.uid() or exists(
    select 1
    from public.organization_members target
    where target.user_id=id
      and public.has_role(target.organization_id,array['venue_owner']::public.app_role[])
  ));
grant select on public.users,public.organization_members to authenticated;

create or replace function public.add_organization_member(
  p_organization_id uuid,
  p_email text,
  p_role public.app_role default 'customer'
) returns uuid language plpgsql security definer set search_path='' as $$
declare target_id uuid;
begin
  if auth.uid() is null then raise exception 'Unauthenticated' using errcode='42501'; end if;
  if not public.has_role(p_organization_id,array['venue_owner']::public.app_role[]) then
    raise exception 'Forbidden' using errcode='42501';
  end if;
  if p_role='super_admin' or length(trim(p_email))<5 or position('@' in p_email)=0 then
    raise exception 'Invalid member' using errcode='22023';
  end if;
  select id into target_id from auth.users where lower(email)=lower(trim(p_email)) limit 1;
  if target_id is null then raise exception 'User not found; ask them to register first' using errcode='23503'; end if;
  insert into public.organization_members(organization_id,user_id,role)
    values(p_organization_id,target_id,p_role)
    on conflict(organization_id,user_id) do update set role=excluded.role;
  return target_id;
end;
$$;

create or replace function public.change_member_role(
  p_organization_id uuid,
  p_user_id uuid,
  p_role public.app_role
) returns boolean language plpgsql security definer set search_path='' as $$
declare current_role public.app_role; owner_count integer;
begin
  if auth.uid() is null or p_role='super_admin' then raise exception 'Invalid member role' using errcode='22023'; end if;
  if not public.has_role(p_organization_id,array['venue_owner']::public.app_role[]) then raise exception 'Forbidden' using errcode='42501'; end if;
  select role into current_role from public.organization_members where organization_id=p_organization_id and user_id=p_user_id for update;
  if current_role is null then raise exception 'Member not found' using errcode='23503'; end if;
  if current_role='venue_owner' and p_role<>'venue_owner' then
    select count(*) into owner_count from public.organization_members where organization_id=p_organization_id and role='venue_owner';
    if owner_count<=1 then raise exception 'Organization must keep one owner' using errcode='22023'; end if;
  end if;
  update public.organization_members set role=p_role where organization_id=p_organization_id and user_id=p_user_id;
  return true;
end;
$$;

create or replace function public.remove_organization_member(
  p_organization_id uuid,
  p_user_id uuid
) returns boolean language plpgsql security definer set search_path='' as $$
declare target_role public.app_role; owner_count integer;
begin
  if auth.uid() is null or not public.has_role(p_organization_id,array['venue_owner']::public.app_role[]) then
    raise exception 'Forbidden' using errcode='42501';
  end if;
  select role into target_role from public.organization_members where organization_id=p_organization_id and user_id=p_user_id for update;
  if target_role is null then raise exception 'Member not found' using errcode='23503'; end if;
  if target_role='venue_owner' then
    select count(*) into owner_count from public.organization_members where organization_id=p_organization_id and role='venue_owner';
    if owner_count<=1 then raise exception 'Organization must keep one owner' using errcode='22023'; end if;
  end if;
  delete from public.organization_members where organization_id=p_organization_id and user_id=p_user_id;
  return true;
end;
$$;

revoke all on function public.add_organization_member(uuid,text,public.app_role),
  public.change_member_role(uuid,uuid,public.app_role),
  public.remove_organization_member(uuid,uuid) from public,anon,authenticated;
grant execute on function public.add_organization_member(uuid,text,public.app_role),
  public.change_member_role(uuid,uuid,public.app_role),
  public.remove_organization_member(uuid,uuid) to authenticated;


-- 0007_certificates.sql
-- e Salon: attendance certificates and public verification.


drop policy if exists certificate_owner_read on public.certificates;
create policy certificate_owner_read on public.certificates
  for select to authenticated
  using (exists (
    select 1
    from public.tickets t
    where t.id = certificates.ticket_id
      and t.organization_id = certificates.organization_id
      and t.customer_id = auth.uid()
  ));

create or replace function public.issue_certificate(p_ticket_id uuid)
returns uuid
language plpgsql
security definer
set search_path = ''
as $$
declare
  ticket_org uuid;
  certificate_id uuid;
begin
  if auth.uid() is null then
    raise exception 'Unauthenticated' using errcode = '42501';
  end if;

  select t.organization_id
    into ticket_org
  from public.tickets t
  where t.id = p_ticket_id
    and t.status = 'issued'
    and exists (select 1 from public.attendance a where a.ticket_id = t.id)
  for update;

  if ticket_org is null then
    raise exception 'Attended issued ticket not found' using errcode = '23503';
  end if;
  if not public.has_role(ticket_org, array['venue_owner','event_manager']::public.app_role[]) then
    raise exception 'Forbidden' using errcode = '42501';
  end if;

  select c.id into certificate_id
  from public.certificates c
  where c.ticket_id = p_ticket_id;
  if certificate_id is not null then
    return certificate_id;
  end if;

  insert into public.certificates(organization_id, ticket_id)
  values (ticket_org, p_ticket_id)
  returning id into certificate_id;
  return certificate_id;
end;
$$;

create or replace function public.verify_certificate(p_verification_code uuid)
returns jsonb
language sql
security definer
stable
set search_path = ''
as $$
  select coalesce(
    (
      select jsonb_build_object(
        'valid', true,
        'certificateId', c.id,
        'verificationCode', c.verification_code,
        'issuedAt', c.issued_at,
        'eventId', e.id,
        'eventTitle', e.title,
        'eventStartsAt', e.starts_at
      )
      from public.certificates c
      join public.tickets t on t.id = c.ticket_id and t.organization_id = c.organization_id
      join public.events e on e.id = t.event_id and e.organization_id = t.organization_id
      where c.verification_code = p_verification_code
        and t.status = 'issued'
    ),
    jsonb_build_object('valid', false)
  );
$$;

revoke all on function public.issue_certificate(uuid), public.verify_certificate(uuid)
  from public, anon, authenticated;
grant execute on function public.issue_certificate(uuid) to authenticated;
grant execute on function public.verify_certificate(uuid) to anon, authenticated;


-- 0008_ticket_checkout_integrity.sql

create table if not exists public.ticket_orders (
 idempotency_key uuid primary key,
 customer_id uuid not null references public.users(id),
 event_id uuid not null references public.events(id),
 ticket_type_id uuid not null references public.ticket_types(id),
 quantity integer not null check(quantity between 1 and 10),
 result jsonb not null,
 created_at timestamptz not null default now()
);
alter table public.ticket_orders enable row level security;
revoke all on public.ticket_orders from public,anon,authenticated;
create or replace function public.purchase_tickets(
  p_event_id uuid,
  p_ticket_type_id uuid,
  p_quantity integer,
  p_idempotency_key uuid
) returns jsonb
language plpgsql security definer set search_path='' as $$
declare event_org uuid; event_title text; kind text; price bigint; type_capacity integer;
  sold_count integer; payment_id uuid; ticket_rows jsonb; order_status text; prior public.ticket_orders;
begin
  if auth.uid() is null then raise exception 'Unauthenticated' using errcode='42501'; end if;
  if p_idempotency_key is null then raise exception 'Missing order key' using errcode='22023'; end if;
  perform pg_catalog.pg_advisory_xact_lock(pg_catalog.hashtextextended(p_idempotency_key::text,0));
  select * into prior from public.ticket_orders where idempotency_key=p_idempotency_key;
  if found then
    if prior.customer_id<>auth.uid() or prior.event_id<>p_event_id or prior.ticket_type_id<>p_ticket_type_id or prior.quantity<>p_quantity then
      raise exception 'Order key already used' using errcode='22023';
    end if;
    return prior.result;
  end if;
  if p_quantity < 1 or p_quantity > 10 then raise exception 'Quantity must be between 1 and 10' using errcode='22023'; end if;
  select e.organization_id,e.title into event_org,event_title
  from public.events e where e.id=p_event_id and e.status='published' for update;
  if event_org is null then raise exception 'Published event not found' using errcode='23503'; end if;
  select t.kind,t.price,t.capacity into kind,price,type_capacity
  from public.ticket_types t
  where t.id=p_ticket_type_id and t.event_id=p_event_id and t.organization_id=event_org
  for update;
  if kind is null then raise exception 'Ticket type not found' using errcode='23503'; end if;
  select count(*) into sold_count from public.tickets
  where ticket_type_id=p_ticket_type_id and status in ('reserved','issued');
  if sold_count+p_quantity > type_capacity then raise exception 'Not enough tickets' using errcode='23P01'; end if;
  if kind<>'free' then
    insert into public.payments(organization_id,customer_id,amount,provider,idempotency_key,status)
    values(event_org,auth.uid(),price*p_quantity*10,'pending_gateway',p_idempotency_key,'pending')
    on conflict(idempotency_key) do nothing
    returning id into payment_id;
    if payment_id is null then raise exception 'Order key already used' using errcode='22023'; end if;
    order_status := 'awaiting_payment';
  else
    order_status := 'issued';
  end if;
  with inserted as (
    insert into public.tickets(organization_id,event_id,ticket_type_id,customer_id,payment_id,status)
    select event_org,p_event_id,p_ticket_type_id,auth.uid(),payment_id,case when kind='free' then 'issued' else 'reserved' end
    from generate_series(1,p_quantity)
    returning id,qr_token,status,created_at
  ) select coalesce(jsonb_agg(jsonb_build_object('id',id,'qr_token',qr_token,'status',status,'created_at',created_at)),'[]'::jsonb)
    into ticket_rows from inserted;
  insert into public.ticket_orders(idempotency_key,customer_id,event_id,ticket_type_id,quantity,result)
  values(p_idempotency_key,auth.uid(),p_event_id,p_ticket_type_id,p_quantity,jsonb_build_object('eventId',p_event_id,'eventTitle',event_title,'quantity',p_quantity,
    'paymentId',payment_id,'status',order_status,'tickets',ticket_rows)) returning result into ticket_rows;
  return ticket_rows;
end;
$$;



-- 0009_order_cancellation.sql

alter table public.payments add column if not exists checkout_started_at timestamptz;
create or replace function public.claim_payment_checkout(p_payment_id uuid) returns boolean
language plpgsql security definer set search_path='' as $$
declare booking uuid;
begin
 select booking_id into booking from public.payments where id=p_payment_id;
 if booking is not null then
   perform 1 from public.bookings where id=booking and status<>'cancelled' for update;
   if not found then return false; end if;
 end if;
 update public.payments set checkout_started_at=clock_timestamp()
 where id=p_payment_id and status='pending' and checkout_started_at is null and provider_reference is null;
 return found;
end; $$;
revoke all on function public.claim_payment_checkout(uuid) from public,anon,authenticated;
grant execute on function public.claim_payment_checkout(uuid) to service_role;
create or replace function public.cancel_ticket_payment(p_payment_id uuid) returns boolean
language plpgsql security definer set search_path='' as $$
declare p public.payments;
begin
 select * into p from public.payments where id=p_payment_id for update;
 if p.id is null or auth.uid() is null then raise exception 'Forbidden' using errcode='42501'; end if;
 if p.customer_id<>auth.uid() and not public.has_role(p.organization_id,array['venue_owner','event_manager']::public.app_role[]) then raise exception 'Forbidden' using errcode='42501'; end if;
 if p.booking_id is not null then raise exception 'Cancel booking instead' using errcode='22023'; end if;
 if p.status='failed' and p.metadata->>'closure_reason'='cancelled' then return true; end if;
 if p.status<>'pending' or p.checkout_started_at is not null or p.provider_reference is not null then raise exception 'Payment requires reconciliation before cancellation' using errcode='22023'; end if;
 update public.payments set status='failed',metadata=metadata || '{"closure_reason":"cancelled"}'::jsonb where id=p.id;
 update public.tickets set status='cancelled' where payment_id=p.id and status='reserved';
 return true;
end; $$;
revoke all on function public.cancel_ticket_payment(uuid) from public,anon,authenticated;
grant execute on function public.cancel_ticket_payment(uuid) to authenticated;
create or replace function public.change_booking_status(p_booking_id uuid,p_status text)
returns boolean language plpgsql security definer set search_path='' as $$
declare org uuid; owner_id uuid; current_status text;
begin
  perform set_config('e_salon.rental_rpc','on',true);
  select organization_id,customer_id,status into org,owner_id,current_status from public.bookings where id=p_booking_id for update;
  if org is null or p_status not in ('confirmed','cancelled') then raise exception 'Invalid booking' using errcode='22023'; end if;
  if p_status='cancelled' then
    perform 1 from public.payments where booking_id=p_booking_id for update;
    if exists(select 1 from public.payments where booking_id=p_booking_id and (status='verified' or (status='pending' and (checkout_started_at is not null or provider_reference is not null)))) then
      raise exception 'Payment requires reconciliation before cancellation' using errcode='22023';
    end if;
  end if;
  if owner_id=auth.uid() and p_status='cancelled' then
    update public.bookings set status='cancelled' where id=p_booking_id and status in ('pending','confirmed');
  elsif public.has_role(org,array['venue_owner','event_manager']::public.app_role[]) then
    if p_status='confirmed' and current_status='cancelled' then raise exception 'Cancelled booking cannot be confirmed' using errcode='22023'; end if;
    update public.bookings set status=p_status,approved_at=case when p_status='confirmed' then clock_timestamp() else approved_at end,
      approved_by=case when p_status='confirmed' then auth.uid() else approved_by end where id=p_booking_id;
  else
    raise exception 'Forbidden' using errcode='42501';
  end if;
  if p_status='cancelled' then
    update public.payments set status='failed',metadata=metadata || '{"closure_reason":"cancelled"}'::jsonb where booking_id=p_booking_id and status='pending';
  end if;
  return true;
end;
$$;



-- 0010_checkout_lifecycle.sql


-- Only new reservations receive deadlines. Historic payments require review.
alter table public.payments add column if not exists expires_at timestamptz;
alter table public.payments alter column expires_at set default (now()+interval '15 minutes');
alter table public.bookings add column if not exists expires_at timestamptz;
alter table public.bookings add column if not exists closure_reason text;
alter table public.bookings alter column expires_at set default (now()+interval '24 hours');
create index if not exists payments_expiry on public.payments(expires_at) where status='pending';
create index if not exists bookings_expiry on public.bookings(expires_at) where status='pending';

-- RLS exposes only customer-facing catalogue data and the customer's history.
create or replace function public.customer_venue_catalog(p_offset integer default 0) returns jsonb
language sql stable security definer set search_path='' as $$
 select coalesce(jsonb_agg(to_jsonb(v)),'[]'::jsonb) from
 (select id,organization_id,name,address,capacity,price,facilities,images,active
 from public.venues where active and auth.uid() is not null order by id
 limit 500 offset greatest(p_offset,0)) v;
$$;
revoke all on function public.customer_venue_catalog(integer) from public,anon,authenticated;
grant execute on function public.customer_venue_catalog(integer) to authenticated;
drop policy if exists customer_equipment_catalog on public.venue_equipment;
create policy customer_equipment_catalog on public.venue_equipment for select to authenticated using(active);
drop policy if exists customer_ticket_type_history on public.ticket_types;
create policy customer_ticket_type_history on public.ticket_types for select to authenticated using(
 exists(select 1 from public.tickets t where t.ticket_type_id=ticket_types.id and t.customer_id=auth.uid())
);
drop policy if exists customer_event_history on public.events;
create policy customer_event_history on public.events for select to authenticated using(
 exists(select 1 from public.tickets t where t.event_id=events.id and t.customer_id=auth.uid())
);
drop policy if exists customer_attendance on public.attendance;
create policy customer_attendance on public.attendance for select to authenticated using(
 exists(select 1 from public.tickets t where t.id=attendance.ticket_id and t.customer_id=auth.uid())
);

-- Internal worker. Booking locks follow venue -> booking -> payment order.
create or replace function public.expire_unstarted_orders(p_org uuid default null) returns integer
language plpgsql security definer set search_path='' as $$
declare b record; r record; changed integer:=0;
begin
 perform set_config('e_salon.rental_rpc','on',true);
 for b in select id,venue_id from public.bookings where status='pending'
   and expires_at<=clock_timestamp() and (p_org is null or organization_id=p_org)
   order by venue_id,id limit 200 loop
   perform 1 from public.venues where id=b.venue_id for update;
   perform 1 from public.bookings where id=b.id and status='pending' and expires_at<=clock_timestamp() for update;
   if not found then continue; end if;
   perform 1 from public.payments where booking_id=b.id order by id for update;
   if exists(select 1 from public.payments where booking_id=b.id and
     (status='verified' or (status='pending' and (checkout_started_at is not null or provider_reference is not null)))) then continue; end if;
   update public.bookings set status='cancelled',closure_reason='expired' where id=b.id;
   update public.payments set status='failed',metadata=metadata||'{"closure_reason":"expired"}'::jsonb
     where booking_id=b.id and status='pending';
   changed:=changed+1;
 end loop;
 for r in select id from public.payments where booking_id is null and status='pending'
   and checkout_started_at is null and provider_reference is null and expires_at<=clock_timestamp()
   and (p_org is null or organization_id=p_org) order by id limit 200 for update skip locked loop
   update public.payments set status='failed',metadata=metadata||'{"closure_reason":"expired"}'::jsonb where id=r.id;
   update public.tickets set status='cancelled' where payment_id=r.id and status='reserved';
   changed:=changed+1;
 end loop;
 return changed;
end; $$;
revoke all on function public.expire_unstarted_orders(uuid) from public,anon,authenticated;
grant execute on function public.expire_unstarted_orders(uuid) to service_role;

create or replace function public.refresh_order_expiry(p_org uuid) returns void
language plpgsql security definer set search_path='' as $$
begin
 if auth.uid() is null then raise exception 'Forbidden' using errcode='42501'; end if;
 if p_org is null then raise exception 'Organization required' using errcode='22023'; end if;
 perform public.expire_unstarted_orders(p_org);
end; $$;
revoke all on function public.refresh_order_expiry(uuid) from public,anon,authenticated;
grant execute on function public.refresh_order_expiry(uuid) to authenticated;

create or replace function public.claim_payment_checkout(p_payment_id uuid) returns boolean
language plpgsql security definer set search_path='' as $$
declare b uuid; v uuid;
begin
 select booking_id into b from public.payments where id=p_payment_id;
 if b is not null then
   select venue_id into v from public.bookings where id=b;
   perform 1 from public.venues where id=v for update;
   perform 1 from public.bookings where id=b and status<>'cancelled'
     and (status='confirmed' or expires_at is null or expires_at>clock_timestamp()) for update;
   if not found then return false; end if;
 end if;
 update public.payments set checkout_started_at=clock_timestamp()
 where id=p_payment_id and status='pending' and checkout_started_at is null and provider_reference is null
   and (expires_at is null or expires_at>clock_timestamp());
 return found;
end; $$;

-- The service can verify only a pending payment with matching amount/reference.
create or replace function public.verify_payment_webhook(p_payment_id uuid,p_provider_reference text,p_amount bigint)
returns jsonb language plpgsql security definer set search_path='' as $$
declare p public.payments; b uuid; v uuid; issued integer:=0;
begin
 if p_amount is null or p_amount<=0 or nullif(trim(p_provider_reference),'') is null then
   raise exception 'Payment amount or reference missing' using errcode='22023'; end if;
 select booking_id into b from public.payments where id=p_payment_id;
 if b is not null then
   select venue_id into v from public.bookings where id=b;
   perform 1 from public.venues where id=v for update;
   perform 1 from public.bookings where id=b and status<>'cancelled' for update;
   if not found then raise exception 'Cancelled booking requires reconciliation' using errcode='22023'; end if;
 end if;
 select * into p from public.payments where id=p_payment_id for update;
 if p.id is null then raise exception 'Payment not found' using errcode='23503'; end if;
 if p.amount<>p_amount then raise exception 'Payment amount mismatch' using errcode='22023'; end if;
 if p.status='verified' then
   if p.provider_reference<>p_provider_reference then raise exception 'Payment reference mismatch' using errcode='22023'; end if;
   return jsonb_build_object('paymentId',p.id,'status','verified');
 end if;
 if p.status<>'pending' then raise exception 'Payment is closed' using errcode='22023'; end if;
 update public.payments set status='verified',provider_reference=p_provider_reference,verified_at=clock_timestamp() where id=p.id;
 update public.tickets set status='issued' where payment_id=p.id and status='reserved';
 get diagnostics issued=row_count;
 if b is not null then
   perform set_config('e_salon.rental_rpc','on',true);
   update public.bookings set status='confirmed',approved_at=clock_timestamp() where id=b;
 end if;
 return jsonb_build_object('paymentId',p.id,'status','verified','issuedTickets',issued);
end; $$;
revoke all on function public.verify_payment_webhook(uuid,text,bigint) from public,anon,authenticated;
grant execute on function public.verify_payment_webhook(uuid,text,bigint) to service_role;
create or replace function public.purchase_tickets(
  p_event_id uuid,
  p_ticket_type_id uuid,
  p_quantity integer,
  p_idempotency_key uuid
) returns jsonb
language plpgsql security definer set search_path='' as $$
declare event_org uuid; event_title text; kind text; price bigint; type_capacity integer;
  sold_count integer; payment_id uuid; ticket_rows jsonb; order_status text; prior public.ticket_orders;
begin
  if auth.uid() is null then raise exception 'Unauthenticated' using errcode='42501'; end if;
  if p_quantity is null or p_quantity<1 or p_quantity>10 then raise exception 'Invalid quantity' using errcode='22023'; end if;
  if p_idempotency_key is null then raise exception 'Missing order key' using errcode='22023'; end if;
  perform pg_catalog.pg_advisory_xact_lock(pg_catalog.hashtextextended(p_idempotency_key::text,0));
  select * into prior from public.ticket_orders where idempotency_key=p_idempotency_key;
  if found then
    if prior.customer_id<>auth.uid() or prior.event_id<>p_event_id or prior.ticket_type_id<>p_ticket_type_id or prior.quantity<>p_quantity then
      raise exception 'Order key already used' using errcode='22023';
    end if;
    select coalesce(jsonb_agg(jsonb_build_object('id',t.id,'qr_token',t.qr_token,'status',t.status,'created_at',t.created_at) order by t.id),'[]'::jsonb)
    into ticket_rows from public.tickets t where t.id in (select (x->>'id')::uuid from jsonb_array_elements(prior.result->'tickets') x);
    return prior.result || jsonb_build_object('tickets',ticket_rows,'status',case
      when exists(select 1 from public.payments where id=(prior.result->>'paymentId')::uuid and status='failed') then 'cancelled'
      when exists(select 1 from public.payments where id=(prior.result->>'paymentId')::uuid and status='verified') then 'issued'
      else prior.result->>'status' end);
  end if;
  if p_quantity < 1 or p_quantity > 10 then raise exception 'Quantity must be between 1 and 10' using errcode='22023'; end if;
  select organization_id into event_org from public.events where id=p_event_id;
  if event_org is not null then perform public.expire_unstarted_orders(event_org); end if;
  select e.organization_id,e.title into event_org,event_title
  from public.events e where e.id=p_event_id and e.status='published' and e.starts_at>clock_timestamp() for update;
  if event_org is null then raise exception 'Published event not found' using errcode='23503'; end if;
  select t.kind,t.price,t.capacity into kind,price,type_capacity
  from public.ticket_types t
  where t.id=p_ticket_type_id and t.event_id=p_event_id and t.organization_id=event_org
  for update;
  if kind is null then raise exception 'Ticket type not found' using errcode='23503'; end if;
  select count(*) into sold_count from public.tickets
  where ticket_type_id=p_ticket_type_id and status in ('reserved','issued');
  if sold_count+p_quantity > type_capacity then raise exception 'Not enough tickets' using errcode='23P01'; end if;
  if kind<>'free' then
    insert into public.payments(organization_id,customer_id,amount,provider,idempotency_key,status)
    values(event_org,auth.uid(),price*p_quantity*10,'pending_gateway',p_idempotency_key,'pending')
    on conflict(idempotency_key) do nothing
    returning id into payment_id;
    if payment_id is null then raise exception 'Order key already used' using errcode='22023'; end if;
    order_status := 'awaiting_payment';
  else
    order_status := 'issued';
  end if;
  with inserted as (
    insert into public.tickets(organization_id,event_id,ticket_type_id,customer_id,payment_id,status)
    select event_org,p_event_id,p_ticket_type_id,auth.uid(),payment_id,case when kind='free' then 'issued' else 'reserved' end
    from generate_series(1,p_quantity)
    returning id,qr_token,status,created_at
  ) select coalesce(jsonb_agg(jsonb_build_object('id',id,'qr_token',qr_token,'status',status,'created_at',created_at) order by id),'[]'::jsonb)
    into ticket_rows from inserted;
  insert into public.ticket_orders(idempotency_key,customer_id,event_id,ticket_type_id,quantity,result)
  values(p_idempotency_key,auth.uid(),p_event_id,p_ticket_type_id,p_quantity,jsonb_build_object('eventId',p_event_id,'eventTitle',event_title,'quantity',p_quantity,
    'paymentId',payment_id,'status',order_status,'tickets',ticket_rows)) returning result into ticket_rows;
  return ticket_rows;
end;
$$;


create or replace function public.change_booking_status(p_booking_id uuid,p_status text)
returns boolean language plpgsql security definer set search_path='' as $$
declare org uuid; owner_id uuid; current_status text;
begin
  perform set_config('e_salon.rental_rpc','on',true);
  perform 1 from public.venues where id=(select venue_id from public.bookings where id=p_booking_id) for update;
  select organization_id,customer_id,status into org,owner_id,current_status from public.bookings where id=p_booking_id for update;
  if auth.uid() is null then raise exception 'Unauthenticated' using errcode='42501'; end if;
  if org is null or p_status is null or p_status not in ('confirmed','cancelled') then raise exception 'Invalid booking' using errcode='22023'; end if;
  if p_status='cancelled' then
    perform 1 from public.payments where booking_id=p_booking_id for update;
    if exists(select 1 from public.payments where booking_id=p_booking_id and (status='verified' or (status='pending' and (checkout_started_at is not null or provider_reference is not null)))) then
      raise exception 'Payment requires reconciliation before cancellation' using errcode='22023';
    end if;
  end if;
  if owner_id=auth.uid() and p_status='cancelled' then
    update public.bookings set status='cancelled' where id=p_booking_id and status in ('pending','confirmed');
  elsif public.has_role(org,array['venue_owner','event_manager']::public.app_role[]) then
    if p_status='confirmed' and current_status='cancelled' then raise exception 'Cancelled booking cannot be confirmed' using errcode='22023'; end if;
    if p_status='confirmed' and current_status='pending' and exists(
      select 1 from public.bookings where id=p_booking_id and expires_at<=clock_timestamp()
    ) then raise exception 'Reservation expired' using errcode='22023'; end if;
    update public.bookings set status=p_status,approved_at=case when p_status='confirmed' then clock_timestamp() else approved_at end,
      approved_by=case when p_status='confirmed' then auth.uid() else approved_by end where id=p_booking_id;
  else
    raise exception 'Forbidden' using errcode='42501';
  end if;
  if p_status='cancelled' then
    update public.payments set status='failed',metadata=metadata || '{"closure_reason":"cancelled"}'::jsonb where booking_id=p_booking_id and status='pending';
  end if;
  return true;
end;
$$;


create or replace function public.create_booking_payment(
  p_booking_id uuid,
  p_provider text default 'gateway'
) returns jsonb language plpgsql security definer set search_path='' as $$
declare booking_org uuid; booking_customer uuid; booking_amount bigint; booking_status text;
  existing public.payments; result public.payments;
begin
  if auth.uid() is null then raise exception 'Unauthenticated' using errcode='42501'; end if;
  -- Use the same lock order as checkout, cancellation and expiry.
  perform 1 from public.venues where id=(select venue_id from public.bookings where id=p_booking_id) for update;
  select b.organization_id,b.customer_id,b.total_amount,b.status
    into booking_org,booking_customer,booking_amount,booking_status
    from public.bookings b where b.id=p_booking_id for update;
  if booking_org is null then raise exception 'Booking not found' using errcode='23503'; end if;
  if booking_customer<>auth.uid() and not public.has_role(booking_org,array['venue_owner','event_manager']::public.app_role[]) then
    raise exception 'Forbidden' using errcode='42501';
  end if;
  if exists(select 1 from public.bookings where id=p_booking_id and status='pending' and expires_at<=clock_timestamp()) then raise exception 'Reservation expired' using errcode='22023'; end if;
  if booking_status='cancelled' then raise exception 'Cancelled booking' using errcode='22023'; end if;
  if coalesce(booking_amount,0)<=0 then raise exception 'Booking has no payable amount' using errcode='22023'; end if;
  perform 1 from public.payments where booking_id=p_booking_id order by id for update;
  -- Payment holds are shorter than rental holds. Replace only payments that
  -- never reached a gateway; ambiguous/verified payments retain their identity.
  update public.payments set status='failed',metadata=metadata||'{"closure_reason":"expired"}'::jsonb
    where booking_id=p_booking_id and status='pending' and expires_at<=clock_timestamp()
      and checkout_started_at is null and provider_reference is null;
  select * into existing from public.payments p
    where p.booking_id=p_booking_id and p.status in ('pending','verified')
    order by p.created_at desc limit 1 for update;
  if existing.id is not null then
    return jsonb_build_object('paymentId',existing.id,'bookingId',p_booking_id,'amount',existing.amount,
      'status',existing.status,'provider',existing.provider,'providerReference',existing.provider_reference);
  end if;
  -- Venue and equipment prices are entered/displayed in تومان; the payment
  -- table and Iranian gateways use ریال, so convert exactly once here.
  insert into public.payments(organization_id,booking_id,customer_id,amount,provider,idempotency_key,status,metadata)
    values(booking_org,p_booking_id,booking_customer,booking_amount*10,coalesce(nullif(trim(p_provider),''),'gateway'),gen_random_uuid(),'pending','{}'::jsonb)
    returning * into result;
  return jsonb_build_object('paymentId',result.id,'bookingId',p_booking_id,'amount',result.amount,
    'status',result.status,'provider',result.provider,'providerReference',result.provider_reference);
end;
$$;


create or replace function public.create_venue_rental(
  p_venue_id uuid,
  p_event_id uuid,
  p_starts_at timestamptz,
  p_ends_at timestamptz,
  p_note text,
  p_equipment jsonb
) returns jsonb language plpgsql security definer set search_path='' as $$
declare org uuid; venue_price bigint; booking_id uuid; total bigint; req record;
  available integer; reserved integer; equip_name text; equip_price bigint;
begin
  if auth.uid() is null then raise exception 'Unauthenticated' using errcode='42501'; end if;
  select organization_id into org from public.venues where id=p_venue_id;
  if org is not null then perform public.expire_unstarted_orders(org); end if;
  perform set_config('e_salon.rental_rpc','on',true);
  if p_starts_at is null or p_ends_at is null or p_starts_at<=clock_timestamp()
    or p_ends_at<=p_starts_at or p_ends_at-p_starts_at>interval '7 days' then raise exception 'Invalid rental time' using errcode='22023'; end if;
  if length(coalesce(p_note,''))>2000 then raise exception 'Rental note too long' using errcode='22023'; end if;
  if jsonb_typeof(coalesce(p_equipment,'[]'::jsonb))<>'array' then raise exception 'Invalid equipment selection' using errcode='22023'; end if;
  if jsonb_array_length(coalesce(p_equipment,'[]'::jsonb))>100 or exists(
    select 1 from jsonb_array_elements(coalesce(p_equipment,'[]'::jsonb)) item
    where jsonb_typeof(item)<>'object' or coalesce(item->>'quantity','') !~ '^[1-9][0-9]{0,5}$'
      or coalesce(item->>'equipment_id','') !~* '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
  ) then raise exception 'Invalid equipment selection' using errcode='22023'; end if;
  select v.organization_id,v.price into org,venue_price from public.venues v where v.id=p_venue_id and v.active for update;
  if org is null then raise exception 'Venue not found or inactive' using errcode='23503'; end if;
  -- A customer may rent any active catalogue venue without becoming a member
  -- of its organization. Only staff may link a rental to an internal event.
  if p_event_id is not null and not public.has_role(org,array['venue_owner','event_manager']::public.app_role[]) then
    raise exception 'Forbidden' using errcode='42501'; end if;
  if p_event_id is not null and not exists(select 1 from public.events e where e.id=p_event_id and e.organization_id=org and e.venue_id=p_venue_id) then
    raise exception 'Invalid event for venue' using errcode='23503';
  end if;
  if exists(select 1 from public.bookings b where b.venue_id=p_venue_id and b.status in ('pending','confirmed')
    and tstzrange(b.starts_at,b.ends_at,'[)') && tstzrange(p_starts_at,p_ends_at,'[)')) then
    raise exception 'Venue unavailable' using errcode='23P01';
  end if;
  total := venue_price;
  insert into public.bookings(organization_id,venue_id,event_id,customer_id,starts_at,ends_at,status,total_amount,customer_note)
  values(org,p_venue_id,p_event_id,auth.uid(),p_starts_at,p_ends_at,'pending',venue_price,coalesce(trim(p_note),''))
  returning id into booking_id;
  for req in select x.equipment_id, sum(x.quantity)::integer quantity
    from jsonb_to_recordset(coalesce(p_equipment,'[]'::jsonb)) as x(equipment_id uuid,quantity integer)
    group by x.equipment_id loop
    if req.quantity<1 then raise exception 'Invalid equipment quantity' using errcode='22023'; end if;
    select e.name,e.quantity,e.unit_price into equip_name,available,equip_price
      from public.venue_equipment e where e.id=req.equipment_id and e.organization_id=org and e.venue_id=p_venue_id and e.active for update;
    if equip_name is null then raise exception 'Equipment not found or inactive' using errcode='23503'; end if;
    select coalesce(sum(be.quantity),0) into reserved
      from public.booking_equipment be join public.bookings b on b.id=be.booking_id
      where be.equipment_id=req.equipment_id and b.status in ('pending','confirmed')
        and tstzrange(b.starts_at,b.ends_at,'[)') && tstzrange(p_starts_at,p_ends_at,'[)');
    if reserved+req.quantity>available then raise exception 'Equipment unavailable' using errcode='23P01'; end if;
    insert into public.booking_equipment(organization_id,booking_id,equipment_id,quantity,unit_price)
      values(org,booking_id,req.equipment_id,req.quantity,equip_price);
    total := total + (equip_price*req.quantity);
  end loop;
  update public.bookings set total_amount=total where id=booking_id;
  return jsonb_build_object('bookingId',booking_id,'status','pending','totalAmount',total);
end;
$$;


-- If Supabase Cron is enabled, cleanup also runs when nobody visits the site.
do $$ begin
 if exists(select 1 from pg_extension where extname='pg_cron') then
   perform cron.schedule('e-salon-expiry','* * * * *','select public.expire_unstarted_orders(null);');
 end if;
end $$;


-- 0011_team_integrity.sql
-- Serialize all team changes within an organization, including existing-member
-- updates through add_organization_member. Run after the preceding migrations.


create or replace function public.change_member_role(
  p_organization_id uuid,
  p_user_id uuid,
  p_role public.app_role
) returns boolean language plpgsql security definer set search_path='' as $$
declare member_role public.app_role;
begin
  if auth.uid() is null then raise exception 'Unauthenticated' using errcode='42501'; end if;

  -- Lock BEFORE authorization and owner counting. At READ COMMITTED, a waiter
  -- evaluates both against the state committed by the previous team change.
  -- Locking only the targeted membership permits two owners to remove each other.
  perform 1 from public.organizations where id=p_organization_id for update;
  if not found then raise exception 'Forbidden' using errcode='42501'; end if;
  if not public.has_role(p_organization_id,array['venue_owner']::public.app_role[]) then
    raise exception 'Forbidden' using errcode='42501';
  end if;
  if p_role is null or p_role='super_admin' then
    raise exception 'Invalid member role' using errcode='22023';
  end if;

  select role into member_role from public.organization_members
    where organization_id=p_organization_id and user_id=p_user_id;
  if member_role is null then raise exception 'Member not found' using errcode='23503'; end if;
  if member_role='venue_owner' and p_role<>'venue_owner' and not exists(
    select 1 from public.organization_members
      where organization_id=p_organization_id and user_id<>p_user_id and role='venue_owner'
  ) then
    raise exception 'Organization must keep one owner' using errcode='22023';
  end if;
  update public.organization_members set role=p_role
    where organization_id=p_organization_id and user_id=p_user_id;
  return true;
end;
$$;

create or replace function public.add_organization_member(
  p_organization_id uuid,
  p_email text,
  p_role public.app_role default 'customer'
) returns uuid language plpgsql security definer set search_path='' as $$
declare target_id uuid;
begin
  if auth.uid() is null then raise exception 'Unauthenticated' using errcode='42501'; end if;
  perform 1 from public.organizations where id=p_organization_id for update;
  if not found then raise exception 'Forbidden' using errcode='42501'; end if;
  if not public.has_role(p_organization_id,array['venue_owner']::public.app_role[]) then
    raise exception 'Forbidden' using errcode='42501';
  end if;
  if p_role is null or p_role='super_admin' or p_email is null
    or length(trim(p_email))<5 or position('@' in p_email)=0 then
    raise exception 'Invalid member' using errcode='22023';
  end if;
  select id into target_id from auth.users where lower(email)=lower(trim(p_email)) limit 1;
  if target_id is null then raise exception 'User not found; ask them to register first' using errcode='23503'; end if;

  if exists(select 1 from public.organization_members
    where organization_id=p_organization_id and user_id=target_id) then
    -- Keep existing UI semantics, with exactly the same last-owner guard used
    -- by the explicit role-change RPC. The organization lock is reentrant.
    perform public.change_member_role(p_organization_id,target_id,p_role);
  else
    insert into public.organization_members(organization_id,user_id,role)
      values(p_organization_id,target_id,p_role);
  end if;
  return target_id;
end;
$$;

create or replace function public.remove_organization_member(
  p_organization_id uuid,
  p_user_id uuid
) returns boolean language plpgsql security definer set search_path='' as $$
declare target_role public.app_role;
begin
  if auth.uid() is null then raise exception 'Unauthenticated' using errcode='42501'; end if;
  perform 1 from public.organizations where id=p_organization_id for update;
  if not found then raise exception 'Forbidden' using errcode='42501'; end if;
  if not public.has_role(p_organization_id,array['venue_owner']::public.app_role[]) then
    raise exception 'Forbidden' using errcode='42501';
  end if;
  select role into target_role from public.organization_members
    where organization_id=p_organization_id and user_id=p_user_id;
  if target_role is null then raise exception 'Member not found' using errcode='23503'; end if;
  if target_role='venue_owner' and not exists(
    select 1 from public.organization_members
      where organization_id=p_organization_id and user_id<>p_user_id and role='venue_owner'
  ) then
    raise exception 'Organization must keep one owner' using errcode='22023';
  end if;
  delete from public.organization_members
    where organization_id=p_organization_id and user_id=p_user_id;
  return true;
end;
$$;

revoke insert,update,delete,truncate,references,trigger on public.organization_members from anon,authenticated;
revoke all on function public.add_organization_member(uuid,text,public.app_role),
  public.change_member_role(uuid,uuid,public.app_role),
  public.remove_organization_member(uuid,uuid) from public,anon,authenticated;
grant execute on function public.add_organization_member(uuid,text,public.app_role),
  public.change_member_role(uuid,uuid,public.app_role),
  public.remove_organization_member(uuid,uuid) to authenticated;


notify pgrst, 'reload schema';
-- 0012_public_listing.sql


-- A public, single-record projection: base-table RLS and grants stay unchanged.
-- Keep the JSON field allowlist explicit so future private columns cannot leak.
create or replace function public.public_listing(p_kind text, p_id uuid)
returns jsonb
language sql
stable
security definer
returns null on null input
set search_path = ''
as $$
  select case p_kind
    when 'venue' then (
      select jsonb_build_object(
        'kind', 'venue',
        'id', v.id,
        'title', v.name,
        'description', null,
        'address', v.address,
        'capacity', v.capacity,
        'images', v.images,
        'facilities', v.facilities,
        'price', v.price,
        'starts_at', null,
        'ends_at', null,
        'venue_name', v.name,
        'ticket_types', '[]'::jsonb
      )
      from public.venues v
      where v.id = p_id and v.active
    )
    when 'event' then (
      select jsonb_build_object(
        'kind', 'event',
        'id', e.id,
        'title', e.title,
        'description', e.description,
        'address', v.address,
        'capacity', e.capacity,
        'images', coalesce(v.images, '{}'::text[]),
        'facilities', coalesce(v.facilities, '{}'::text[]),
        'price', (
          select min(t.price)
          from public.ticket_types t
          where t.organization_id = e.organization_id and t.event_id = e.id
        ),
        'starts_at', e.starts_at,
        'ends_at', e.ends_at,
        'venue_name', v.name,
        'ticket_types', (
          select coalesce(jsonb_agg(jsonb_build_object(
            'name', t.name,
            'kind', t.kind,
            'price', t.price,
            'capacity', t.capacity
          ) order by t.price, t.name, t.id), '[]'::jsonb)
          from public.ticket_types t
          where t.organization_id = e.organization_id and t.event_id = e.id
        )
      )
      from public.events e
      -- A published event does not publish an otherwise hidden venue's fields.
      left join public.venues v on v.id = e.venue_id
        and v.organization_id = e.organization_id and v.active
      where e.id = p_id and e.status = 'published'
    )
    else null
  end;
$$;

revoke all on function public.public_listing(text, uuid) from public, anon, authenticated;
grant execute on function public.public_listing(text, uuid) to anon, authenticated;

comment on function public.public_listing(text, uuid) is
  'Public allowlisted venue/event details. Hidden or missing records return null. Prices are in toman; no customer, organization, booking, payment, or QR data is exposed.';

notify pgrst, 'reload schema';

-- 0013_public_catalog_schedule.sql

-- Public discovery reads only published information. The extra row is for pagination.
create or replace function public.public_catalog(
  p_kind text,
  p_search text default '',
  p_min_capacity integer default null,
  p_max_price bigint default null,
  p_offset integer default 0,
  p_day date default null
) returns jsonb
language sql stable security definer set search_path = ''
as $$
  with candidates as (
    select v.id, 'venue'::text as kind, v.name as title, v.address,
      v.capacity, v.price, v.images, null::timestamptz as starts_at
    from public.venues v
    where p_kind = 'venue' and v.active
    union all
    select e.id, 'event', e.title, v.address, e.capacity,
      (select min(t.price) from public.ticket_types t
       where t.event_id = e.id and t.organization_id = e.organization_id),
      coalesce(v.images, '{}'::text[]), e.starts_at
    from public.events e
    left join public.venues v on v.id = e.venue_id
      and v.organization_id = e.organization_id and v.active
    where p_kind = 'event' and e.status = 'published' and e.starts_at > now()
      and (p_day is null or (e.starts_at at time zone 'Asia/Tehran')::date = p_day)
  ), page as (
    select *
    from candidates
    where strpos(lower(title || ' ' || coalesce(address, '')),
        lower(left(btrim(coalesce(p_search, '')), 120))) > 0
      and (p_min_capacity is null or capacity >= p_min_capacity)
      and (p_max_price is null or price <= p_max_price)
    order by starts_at nulls last, id
    limit 25 offset greatest(coalesce(p_offset, 0), 0)
  )
  select jsonb_build_object(
    'items', coalesce((select jsonb_agg(to_jsonb(row_item) order by starts_at nulls last, id)
      from (select * from page order by starts_at nulls last, id limit 24) row_item), '[]'::jsonb),
    'has_more', (select count(*) > 24 from page)
  );
$$;

create or replace function public.public_venue_schedule(p_venue_id uuid, p_day date)
returns jsonb
language sql stable strict security definer set search_path = ''
as $$
  with requested_day as (
    select p_day::timestamp at time zone 'Asia/Tehran' as starts_at,
      (p_day + 1)::timestamp at time zone 'Asia/Tehran' as ends_at
    where isfinite(p_day) and p_day between date '2000-01-01' and date '2200-12-31'
  ), occupied as (
    select b.starts_at, b.ends_at from public.bookings b
    where b.venue_id = p_venue_id and b.status in ('pending', 'confirmed')
    union all
    select a.starts_at, a.ends_at from public.venue_availability a
    where a.venue_id = p_venue_id
  ), day_blocks as (
    select greatest(o.starts_at, d.starts_at) as starts_at,
      least(o.ends_at, d.ends_at) as ends_at
    from occupied o cross join requested_day d
    where o.starts_at < d.ends_at and o.ends_at > d.starts_at
  )
  select jsonb_build_object(
    'base_price', v.price,
    'blocked', coalesce((select jsonb_agg(to_jsonb(b) order by b.starts_at, b.ends_at)
      from day_blocks b), '[]'::jsonb),
    'equipment', coalesce((select jsonb_agg(jsonb_build_object(
      'id', q.id, 'name', q.name, 'quantity', q.quantity, 'unit_price', q.unit_price
    ) order by q.name, q.id) from public.venue_equipment q
      where q.venue_id = v.id and q.organization_id = v.organization_id and q.active), '[]'::jsonb)
  )
  from public.venues v
  where v.id = p_venue_id and v.active and exists(select 1 from requested_day);
$$;

revoke all on function public.public_catalog(text,text,integer,bigint,integer,date),
  public.public_venue_schedule(uuid,date) from public, anon, authenticated;
grant execute on function public.public_catalog(text,text,integer,bigint,integer,date),
  public.public_venue_schedule(uuid,date) to anon, authenticated;
notify pgrst, 'reload schema';


commit;
