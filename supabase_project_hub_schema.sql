-- Project-scoped manager/foreman collaboration for Eden.
-- Run after supabase_schema.sql in Supabase SQL Editor.

create table if not exists public.eden_project_hubs (
    id uuid primary key,
    owner_user_id uuid not null references auth.users(id) on delete cascade,
    project_name text not null,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now()
);

create table if not exists public.eden_project_hub_members (
    project_id uuid not null references public.eden_project_hubs(id) on delete cascade,
    user_id uuid not null references auth.users(id) on delete cascade,
    role text not null default 'foreman' check (role = 'foreman'),
    added_at timestamptz not null default now(),
    primary key (project_id, user_id)
);

create table if not exists public.eden_project_hub_invitations (
    id uuid primary key default gen_random_uuid(),
    project_id uuid not null references public.eden_project_hubs(id) on delete cascade,
    invited_email text not null,
    invited_by uuid not null references auth.users(id) on delete cascade,
    created_at timestamptz not null default now(),
    accepted_at timestamptz
);

create unique index if not exists eden_project_hub_pending_invitation_idx
    on public.eden_project_hub_invitations
    (project_id, lower(invited_email))
    where accepted_at is null;

create table if not exists public.eden_project_hub_messages (
    id uuid primary key default gen_random_uuid(),
    project_id uuid not null references public.eden_project_hubs(id) on delete cascade,
    sender_user_id uuid not null references auth.users(id) on delete cascade,
    message text not null check (length(trim(message)) between 1 and 4000),
    created_at timestamptz not null default now()
);

create index if not exists eden_project_hub_messages_project_created_idx
    on public.eden_project_hub_messages(project_id, created_at);

create table if not exists public.eden_project_hub_daily_logs (
    id uuid primary key default gen_random_uuid(),
    project_id uuid not null references public.eden_project_hubs(id) on delete cascade,
    author_user_id uuid not null references auth.users(id) on delete cascade,
    log_date date not null,
    work_completed text not null check (length(trim(work_completed)) > 0),
    details jsonb not null default '{}'::jsonb,
    created_at timestamptz not null default now()
);

create unique index if not exists eden_project_hub_daily_logs_id_project_idx
    on public.eden_project_hub_daily_logs(id, project_id);

create index if not exists eden_project_hub_daily_logs_project_date_idx
    on public.eden_project_hub_daily_logs(project_id, log_date desc, created_at desc);

create table if not exists public.eden_project_hub_files (
    id uuid primary key default gen_random_uuid(),
    project_id uuid not null references public.eden_project_hubs(id) on delete cascade,
    daily_log_id uuid references public.eden_project_hub_daily_logs(id) on delete set null,
    uploaded_by uuid not null references auth.users(id) on delete cascade,
    kind text not null check (kind in ('blueprint', 'daily_log')),
    original_name text not null,
    storage_path text not null unique,
    content_type text not null,
    size_bytes bigint not null check (size_bytes > 0),
    created_at timestamptz not null default now(),
    constraint eden_project_hub_file_log_project_fk
        foreign key (daily_log_id, project_id)
        references public.eden_project_hub_daily_logs(id, project_id)
        on delete cascade
);

create index if not exists eden_project_hub_files_project_kind_created_idx
    on public.eden_project_hub_files(project_id, kind, created_at desc);

create or replace function public.eden_project_hub_is_owner(p_project_id uuid)
returns boolean
language sql
stable
security definer
set search_path = public
as $$
    select exists (
        select 1
        from public.eden_project_hubs h
        where h.id = p_project_id
          and h.owner_user_id = (select auth.uid())
    );
$$;

create or replace function public.eden_project_hub_can_access(p_project_id uuid)
returns boolean
language sql
stable
security definer
set search_path = public
as $$
    select public.eden_project_hub_is_owner(p_project_id)
        or exists (
            select 1
            from public.eden_project_hub_members m
            where m.project_id = p_project_id
              and m.user_id = (select auth.uid())
        );
$$;

create or replace function public.eden_project_hub_storage_access(p_path text)
returns boolean
language plpgsql
stable
security definer
set search_path = public
as $$
declare
    hub_id uuid;
begin
    hub_id := split_part(p_path, '/', 1)::uuid;
    return public.eden_project_hub_can_access(hub_id);
exception
    when invalid_text_representation then
        return false;
end;
$$;

create or replace function public.accept_eden_project_hub_invitation(
    p_invitation_id uuid
)
returns uuid
language plpgsql
security definer
set search_path = public
as $$
declare
    hub_id uuid;
    current_email text;
begin
    current_email := lower(coalesce((select auth.jwt() ->> 'email'), ''));

    select i.project_id
      into hub_id
      from public.eden_project_hub_invitations i
     where i.id = p_invitation_id
       and i.accepted_at is null
       and lower(i.invited_email) = current_email
     for update;

    if hub_id is null then
        raise exception 'Invitation not found or email does not match.';
    end if;

    insert into public.eden_project_hub_members(project_id, user_id, role)
    values (hub_id, (select auth.uid()), 'foreman')
    on conflict (project_id, user_id) do nothing;

    update public.eden_project_hub_invitations
       set accepted_at = now()
     where id = p_invitation_id;

    return hub_id;
end;
$$;

revoke all on function public.eden_project_hub_is_owner(uuid) from public;
revoke all on function public.eden_project_hub_can_access(uuid) from public;
revoke all on function public.eden_project_hub_storage_access(text) from public;
revoke all on function public.accept_eden_project_hub_invitation(uuid) from public;
grant execute on function public.eden_project_hub_is_owner(uuid) to authenticated;
grant execute on function public.eden_project_hub_can_access(uuid) to authenticated;
grant execute on function public.eden_project_hub_storage_access(text) to authenticated;
grant execute on function public.accept_eden_project_hub_invitation(uuid) to authenticated;

alter table public.eden_project_hubs enable row level security;
alter table public.eden_project_hub_members enable row level security;
alter table public.eden_project_hub_invitations enable row level security;
alter table public.eden_project_hub_messages enable row level security;
alter table public.eden_project_hub_daily_logs enable row level security;
alter table public.eden_project_hub_files enable row level security;

drop policy if exists eden_project_hubs_select_accessible
    on public.eden_project_hubs;
create policy eden_project_hubs_select_accessible
    on public.eden_project_hubs for select to authenticated
    using (public.eden_project_hub_can_access(id));

drop policy if exists eden_project_hubs_insert_owner
    on public.eden_project_hubs;
create policy eden_project_hubs_insert_owner
    on public.eden_project_hubs for insert to authenticated
    with check (owner_user_id = (select auth.uid()));

drop policy if exists eden_project_hubs_update_owner
    on public.eden_project_hubs;
create policy eden_project_hubs_update_owner
    on public.eden_project_hubs for update to authenticated
    using (owner_user_id = (select auth.uid()))
    with check (owner_user_id = (select auth.uid()));

drop policy if exists eden_project_hub_members_select_accessible
    on public.eden_project_hub_members;
create policy eden_project_hub_members_select_accessible
    on public.eden_project_hub_members for select to authenticated
    using (public.eden_project_hub_can_access(project_id));

drop policy if exists eden_project_hub_invitations_select_owner_or_invitee
    on public.eden_project_hub_invitations;
create policy eden_project_hub_invitations_select_owner_or_invitee
    on public.eden_project_hub_invitations for select to authenticated
    using (
        public.eden_project_hub_is_owner(project_id)
        or lower(invited_email) = lower(coalesce((select auth.jwt() ->> 'email'), ''))
    );

drop policy if exists eden_project_hub_invitations_insert_owner
    on public.eden_project_hub_invitations;
create policy eden_project_hub_invitations_insert_owner
    on public.eden_project_hub_invitations for insert to authenticated
    with check (
        invited_by = (select auth.uid())
        and public.eden_project_hub_is_owner(project_id)
    );

drop policy if exists eden_project_hub_invitations_delete_owner
    on public.eden_project_hub_invitations;
create policy eden_project_hub_invitations_delete_owner
    on public.eden_project_hub_invitations for delete to authenticated
    using (public.eden_project_hub_is_owner(project_id));

drop policy if exists eden_project_hub_messages_select_member
    on public.eden_project_hub_messages;
create policy eden_project_hub_messages_select_member
    on public.eden_project_hub_messages for select to authenticated
    using (public.eden_project_hub_can_access(project_id));

drop policy if exists eden_project_hub_messages_insert_member
    on public.eden_project_hub_messages;
create policy eden_project_hub_messages_insert_member
    on public.eden_project_hub_messages for insert to authenticated
    with check (
        sender_user_id = (select auth.uid())
        and public.eden_project_hub_can_access(project_id)
    );

drop policy if exists eden_project_hub_daily_logs_select_member
    on public.eden_project_hub_daily_logs;
create policy eden_project_hub_daily_logs_select_member
    on public.eden_project_hub_daily_logs for select to authenticated
    using (public.eden_project_hub_can_access(project_id));

drop policy if exists eden_project_hub_daily_logs_insert_member
    on public.eden_project_hub_daily_logs;
create policy eden_project_hub_daily_logs_insert_member
    on public.eden_project_hub_daily_logs for insert to authenticated
    with check (
        author_user_id = (select auth.uid())
        and public.eden_project_hub_can_access(project_id)
    );

drop policy if exists eden_project_hub_daily_logs_update_author_or_owner
    on public.eden_project_hub_daily_logs;
create policy eden_project_hub_daily_logs_update_author_or_owner
    on public.eden_project_hub_daily_logs for update to authenticated
    using (
        author_user_id = (select auth.uid())
        or public.eden_project_hub_is_owner(project_id)
    )
    with check (
        public.eden_project_hub_can_access(project_id)
        and (
            author_user_id = (select auth.uid())
            or public.eden_project_hub_is_owner(project_id)
        )
    );

drop policy if exists eden_project_hub_files_select_member
    on public.eden_project_hub_files;
create policy eden_project_hub_files_select_member
    on public.eden_project_hub_files for select to authenticated
    using (public.eden_project_hub_can_access(project_id));

drop policy if exists eden_project_hub_files_insert_member
    on public.eden_project_hub_files;
create policy eden_project_hub_files_insert_member
    on public.eden_project_hub_files for insert to authenticated
    with check (
        uploaded_by = (select auth.uid())
        and public.eden_project_hub_can_access(project_id)
    );

insert into storage.buckets (id, name, public, file_size_limit, allowed_mime_types)
values (
    'eden-project-hub-files',
    'eden-project-hub-files',
    false,
    104857600,
    array['application/pdf', 'image/jpeg', 'image/png', 'image/webp']
)
on conflict (id) do update
set public = false,
    file_size_limit = excluded.file_size_limit,
    allowed_mime_types = excluded.allowed_mime_types;

drop policy if exists eden_project_hub_storage_select_accessible
    on storage.objects;
create policy eden_project_hub_storage_select_accessible
    on storage.objects for select to authenticated
    using (
        bucket_id = 'eden-project-hub-files'
        and public.eden_project_hub_storage_access(name)
    );

drop policy if exists eden_project_hub_storage_insert_accessible
    on storage.objects;
create policy eden_project_hub_storage_insert_accessible
    on storage.objects for insert to authenticated
    with check (
        bucket_id = 'eden-project-hub-files'
        and public.eden_project_hub_storage_access(name)
    );
