begin;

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
