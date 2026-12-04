begin;
alter table public.payments add column if not exists checkout_started_at timestamptz;
create or replace function public.claim_payment_checkout(p_payment_id uuid) returns boolean
language plpgsql security definer set search_path='' as $$
declare booking uuid;
begin
 select booking_id into booking from public.payments where id=p_payment_id;
 if booking is not null then
   perform 1 from public.bookings where id=booking and status<>'cancelled' for update;
   if not found then return false; end if;
 end if;
 update public.payments set checkout_started_at=clock_timestamp()
 where id=p_payment_id and status='pending' and checkout_started_at is null and provider_reference is null;
 return found;
end; $$;
revoke all on function public.claim_payment_checkout(uuid) from public,anon,authenticated;
grant execute on function public.claim_payment_checkout(uuid) to service_role;
create or replace function public.cancel_ticket_payment(p_payment_id uuid) returns boolean
language plpgsql security definer set search_path='' as $$
declare p public.payments;
begin
 select * into p from public.payments where id=p_payment_id for update;
 if p.id is null or auth.uid() is null then raise exception 'Forbidden' using errcode='42501'; end if;
 if p.customer_id<>auth.uid() and not public.has_role(p.organization_id,array['venue_owner','event_manager']::public.app_role[]) then raise exception 'Forbidden' using errcode='42501'; end if;
 if p.booking_id is not null then raise exception 'Cancel booking instead' using errcode='22023'; end if;
 if p.status='failed' and p.metadata->>'closure_reason'='cancelled' then return true; end if;
 if p.status<>'pending' or p.checkout_started_at is not null or p.provider_reference is not null then raise exception 'Payment requires reconciliation before cancellation' using errcode='22023'; end if;
 update public.payments set status='failed',metadata=metadata || '{"closure_reason":"cancelled"}'::jsonb where id=p.id;
 update public.tickets set status='cancelled' where payment_id=p.id and status='reserved';
 return true;
end; $$;
revoke all on function public.cancel_ticket_payment(uuid) from public,anon,authenticated;
grant execute on function public.cancel_ticket_payment(uuid) to authenticated;
create or replace function public.change_booking_status(p_booking_id uuid,p_status text)
returns boolean language plpgsql security definer set search_path='' as $$
declare org uuid; owner_id uuid; current_status text;
begin
  perform set_config('e_salon.rental_rpc','on',true);
  select organization_id,customer_id,status into org,owner_id,current_status from public.bookings where id=p_booking_id for update;
  if org is null or p_status not in ('confirmed','cancelled') then raise exception 'Invalid booking' using errcode='22023'; end if;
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

commit;
