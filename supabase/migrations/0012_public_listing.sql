begin;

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
commit;
