-- Serialize all team changes within an organization, including existing-member
-- updates through add_organization_member. Run after the preceding migrations.
begin;

create or replace function public.change_member_role(
  p_organization_id uuid,
  p_user_id uuid,
  p_role public.app_role
) returns boolean language plpgsql security definer set search_path='' as $$
declare member_role public.app_role;
begin
  if auth.uid() is null then raise exception 'Unauthenticated' using errcode='42501'; end if;

  -- Lock BEFORE authorization and owner counting. At READ COMMITTED, a waiter
  -- evaluates both against the state committed by the previous team change.
  -- Locking only the targeted membership permits two owners to remove each other.
  perform 1 from public.organizations where id=p_organization_id for update;
  if not found then raise exception 'Forbidden' using errcode='42501'; end if;
  if not public.has_role(p_organization_id,array['venue_owner']::public.app_role[]) then
    raise exception 'Forbidden' using errcode='42501';
  end if;
  if p_role is null or p_role='super_admin' then
    raise exception 'Invalid member role' using errcode='22023';
  end if;

  select role into member_role from public.organization_members
    where organization_id=p_organization_id and user_id=p_user_id;
  if member_role is null then raise exception 'Member not found' using errcode='23503'; end if;
  if member_role='venue_owner' and p_role<>'venue_owner' and not exists(
    select 1 from public.organization_members
      where organization_id=p_organization_id and user_id<>p_user_id and role='venue_owner'
  ) then
    raise exception 'Organization must keep one owner' using errcode='22023';
  end if;
  update public.organization_members set role=p_role
    where organization_id=p_organization_id and user_id=p_user_id;
  return true;
end;
$$;

create or replace function public.add_organization_member(
  p_organization_id uuid,
  p_email text,
  p_role public.app_role default 'customer'
) returns uuid language plpgsql security definer set search_path='' as $$
declare target_id uuid;
begin
  if auth.uid() is null then raise exception 'Unauthenticated' using errcode='42501'; end if;
  perform 1 from public.organizations where id=p_organization_id for update;
  if not found then raise exception 'Forbidden' using errcode='42501'; end if;
  if not public.has_role(p_organization_id,array['venue_owner']::public.app_role[]) then
    raise exception 'Forbidden' using errcode='42501';
  end if;
  if p_role is null or p_role='super_admin' or p_email is null
    or length(trim(p_email))<5 or position('@' in p_email)=0 then
    raise exception 'Invalid member' using errcode='22023';
  end if;
  select id into target_id from auth.users where lower(email)=lower(trim(p_email)) limit 1;
  if target_id is null then raise exception 'User not found; ask them to register first' using errcode='23503'; end if;

  if exists(select 1 from public.organization_members
    where organization_id=p_organization_id and user_id=target_id) then
    -- Keep existing UI semantics, with exactly the same last-owner guard used
    -- by the explicit role-change RPC. The organization lock is reentrant.
    perform public.change_member_role(p_organization_id,target_id,p_role);
  else
    insert into public.organization_members(organization_id,user_id,role)
      values(p_organization_id,target_id,p_role);
  end if;
  return target_id;
end;
$$;

create or replace function public.remove_organization_member(
  p_organization_id uuid,
  p_user_id uuid
) returns boolean language plpgsql security definer set search_path='' as $$
declare target_role public.app_role;
begin
  if auth.uid() is null then raise exception 'Unauthenticated' using errcode='42501'; end if;
  perform 1 from public.organizations where id=p_organization_id for update;
  if not found then raise exception 'Forbidden' using errcode='42501'; end if;
  if not public.has_role(p_organization_id,array['venue_owner']::public.app_role[]) then
    raise exception 'Forbidden' using errcode='42501';
  end if;
  select role into target_role from public.organization_members
    where organization_id=p_organization_id and user_id=p_user_id;
  if target_role is null then raise exception 'Member not found' using errcode='23503'; end if;
  if target_role='venue_owner' and not exists(
    select 1 from public.organization_members
      where organization_id=p_organization_id and user_id<>p_user_id and role='venue_owner'
  ) then
    raise exception 'Organization must keep one owner' using errcode='22023';
  end if;
  delete from public.organization_members
    where organization_id=p_organization_id and user_id=p_user_id;
  return true;
end;
$$;

revoke insert,update,delete,truncate,references,trigger on public.organization_members from anon,authenticated;
revoke all on function public.add_organization_member(uuid,text,public.app_role),
  public.change_member_role(uuid,uuid,public.app_role),
  public.remove_organization_member(uuid,uuid) from public,anon,authenticated;
grant execute on function public.add_organization_member(uuid,text,public.app_role),
  public.change_member_role(uuid,uuid,public.app_role),
  public.remove_organization_member(uuid,uuid) to authenticated;
commit;
