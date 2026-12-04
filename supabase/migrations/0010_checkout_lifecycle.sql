begin;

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
commit;
