-- e Salon: safe repair for a partially-applied 0002_persistence migration.
-- Run this after 0001_initial.sql when 0002_persistence.sql reports that
-- updated_at or another 0002 object already exists. It does not delete data.
begin;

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
commit;
