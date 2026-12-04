begin;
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

commit;
