-- e Salon: payment intents, booking checkout and trusted verification webhook.
-- Run after 0004_venue_rentals.sql.
begin;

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
commit;
