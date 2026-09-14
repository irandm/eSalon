-- e Salon: organization team management and server-side role administration.
-- Run after 0005_payment_checkout.sql.
begin;

alter table public.users add column if not exists email text not null default '';
update public.users u set email=coalesce(a.email,'')
from auth.users a where a.id=u.id and coalesce(u.email,'')='';

create or replace function public.handle_new_user() returns trigger
language plpgsql security definer set search_path='' as $$
begin
  insert into public.users(id,full_name,email)
  values(new.id,left(coalesce(new.raw_user_meta_data->>'full_name',''),100),coalesce(new.email,''))
  on conflict(id) do update set full_name=excluded.full_name,email=excluded.email;
  return new;
end;
$$;

drop policy if exists organization_staff_members_read on public.organization_members;
create policy organization_staff_members_read on public.organization_members for select to authenticated
  using(user_id=auth.uid() or public.has_role(organization_id,array['venue_owner']::public.app_role[]));
drop policy if exists organization_staff_profiles_read on public.users;
create policy organization_staff_profiles_read on public.users for select to authenticated
  using(id=auth.uid() or exists(
    select 1
    from public.organization_members target
    where target.user_id=id
      and public.has_role(target.organization_id,array['venue_owner']::public.app_role[])
  ));
grant select on public.users,public.organization_members to authenticated;

create or replace function public.add_organization_member(
  p_organization_id uuid,
  p_email text,
  p_role public.app_role default 'customer'
) returns uuid language plpgsql security definer set search_path='' as $$
declare target_id uuid;
begin
  if auth.uid() is null then raise exception 'Unauthenticated' using errcode='42501'; end if;
  if not public.has_role(p_organization_id,array['venue_owner']::public.app_role[]) then
    raise exception 'Forbidden' using errcode='42501';
  end if;
  if p_role='super_admin' or length(trim(p_email))<5 or position('@' in p_email)=0 then
    raise exception 'Invalid member' using errcode='22023';
  end if;
  select id into target_id from auth.users where lower(email)=lower(trim(p_email)) limit 1;
  if target_id is null then raise exception 'User not found; ask them to register first' using errcode='23503'; end if;
  insert into public.organization_members(organization_id,user_id,role)
    values(p_organization_id,target_id,p_role)
    on conflict(organization_id,user_id) do update set role=excluded.role;
  return target_id;
end;
$$;

create or replace function public.change_member_role(
  p_organization_id uuid,
  p_user_id uuid,
  p_role public.app_role
) returns boolean language plpgsql security definer set search_path='' as $$
declare current_role public.app_role; owner_count integer;
begin
  if auth.uid() is null or p_role='super_admin' then raise exception 'Invalid member role' using errcode='22023'; end if;
  if not public.has_role(p_organization_id,array['venue_owner']::public.app_role[]) then raise exception 'Forbidden' using errcode='42501'; end if;
  select role into current_role from public.organization_members where organization_id=p_organization_id and user_id=p_user_id for update;
  if current_role is null then raise exception 'Member not found' using errcode='23503'; end if;
  if current_role='venue_owner' and p_role<>'venue_owner' then
    select count(*) into owner_count from public.organization_members where organization_id=p_organization_id and role='venue_owner';
    if owner_count<=1 then raise exception 'Organization must keep one owner' using errcode='22023'; end if;
  end if;
  update public.organization_members set role=p_role where organization_id=p_organization_id and user_id=p_user_id;
  return true;
end;
$$;

create or replace function public.remove_organization_member(
  p_organization_id uuid,
  p_user_id uuid
) returns boolean language plpgsql security definer set search_path='' as $$
declare target_role public.app_role; owner_count integer;
begin
  if auth.uid() is null or not public.has_role(p_organization_id,array['venue_owner']::public.app_role[]) then
    raise exception 'Forbidden' using errcode='42501';
  end if;
  select role into target_role from public.organization_members where organization_id=p_organization_id and user_id=p_user_id for update;
  if target_role is null then raise exception 'Member not found' using errcode='23503'; end if;
  if target_role='venue_owner' then
    select count(*) into owner_count from public.organization_members where organization_id=p_organization_id and role='venue_owner';
    if owner_count<=1 then raise exception 'Organization must keep one owner' using errcode='22023'; end if;
  end if;
  delete from public.organization_members where organization_id=p_organization_id and user_id=p_user_id;
  return true;
end;
$$;

revoke all on function public.add_organization_member(uuid,text,public.app_role),
  public.change_member_role(uuid,uuid,public.app_role),
  public.remove_organization_member(uuid,uuid) from public,anon,authenticated;
grant execute on function public.add_organization_member(uuid,text,public.app_role),
  public.change_member_role(uuid,uuid,public.app_role),
  public.remove_organization_member(uuid,uuid) to authenticated;
commit;
