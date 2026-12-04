-- e Salon: attendance certificates and public verification.
begin;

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
commit;
