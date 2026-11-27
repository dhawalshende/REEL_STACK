-- Layer 8: Pending Instagram Reels queue for Telegram -> Laptop sync
-- Run via Supabase SQL Editor or `supabase db push` / MCP `apply_migration`.

create table if not exists public.pending_reels (
    id uuid primary key default gen_random_uuid(),
    reel_id text,
    url text not null,
    user_notes text not null default '',
    status text not null default 'pending' check (status in ('pending', 'done', 'failed')),
    error_message text,
    telegram_message_id bigint,
    created_at timestamptz not null default now(),
    processed_at timestamptz
);

create index if not exists idx_pending_reels_status_created
    on public.pending_reels (status, created_at asc);

-- Prevent duplicate pending rows for the same reel shortcode
create unique index if not exists idx_pending_reels_unique_active
    on public.pending_reels (reel_id)
    where status = 'pending' and reel_id is not null;

-- Lock down direct public access; Edge Function & laptop sync use service_role key
alter table public.pending_reels enable row level security;
