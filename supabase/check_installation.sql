-- Read-only installation checks for Supabase SQL Editor. No customer data.
select name,
 case when to_regprocedure(signature) is not null then 'OK' else 'MISSING' end as result
from (values
 ('Customer catalogue','public.customer_venue_catalog(integer)'),
 ('Rental checkout','public.create_venue_rental(uuid,uuid,timestamptz,timestamptz,text,jsonb)'),
 ('Ticket checkout','public.purchase_tickets(uuid,uuid,integer,uuid)'),
 ('Order expiry','public.refresh_order_expiry(uuid)'),
 ('Check-in','public.check_in(uuid)'),
 ('Certificates','public.issue_certificate(uuid)'),
 ('Team management','public.change_member_role(uuid,uuid,public.app_role)')
) checks(name,signature);

select table_name,column_name from information_schema.columns
where table_schema='public' and
 ((table_name in ('bookings','payments') and column_name='expires_at')
 or (table_name='payments' and column_name='checkout_started_at'));

-- Must return no rows: an exposed table without row-level security.
select relname as table_without_rls from pg_class c
join pg_namespace n on n.oid=c.relnamespace
where n.nspname='public' and c.relkind='r' and not c.relrowsecurity;

-- All three flags must be false for browser sessions.
select has_function_privilege('authenticated','public.verify_payment_webhook(uuid,text,bigint)','EXECUTE') as can_forge_payment,
 has_function_privilege('authenticated','public.claim_payment_checkout(uuid)','EXECUTE') as can_claim_checkout,
 has_table_privilege('authenticated','public.organization_members','UPDATE') as can_write_members_directly;

select exists(select 1 from pg_extension where extname='pg_cron') as cron_installed;
