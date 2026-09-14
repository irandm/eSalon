-- e Salon: event operations, ticket ordering and attendance hardening.
-- Run after 0001_initial.sql and 0002_persistence.sql (or 0002_repair.sql).
begin;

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
commit;
