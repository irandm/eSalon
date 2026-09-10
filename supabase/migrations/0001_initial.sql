begin;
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
commit;
