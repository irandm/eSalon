-- e Salon: complete venue rental with equipment inventory and timed allocation.
-- Run after 0003_event_ticketing.sql.
begin;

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
commit;
