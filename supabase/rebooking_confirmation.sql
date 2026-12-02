-- One row per booking an agent has confirmed on the rebooking page.
-- Confirm records the agent's decision only; the booking itself is made in Southwest's systems.
--
-- The server (server.py) inserts into this table and reads it to build the waiting list, to subtract
-- seats already used (effective availability) and for `python -m timing_report`. It therefore needs a
-- Supabase key that is allowed to SELECT and INSERT on this table. That key stays in .env on the server
-- (SUPABASE_KEY); it is never sent to the browser and never committed.

create table if not exists rebooking_confirmation (
    booking_id        text primary key,          -- unique: a double click cannot confirm twice
    suggestion_status text not null check (suggestion_status in ('ready_to_confirm', 'split_party_confirm')),
    source            text not null,             -- 'model' or 'rules_fallback'
    legs              jsonb not null,            -- [{"flight_no", "departure", "passengers"}, ...]
    documentation_line text,                     -- STORM WAIVER DEN NOV26 <confirmation>; null if not covered
    notes             jsonb not null default '[]'::jsonb,  -- split cross-references [{"flight_no", "text"}]
    opened_at         timestamptz,               -- first time the agent opened the booking (null if never opened)
    confirmed_at      timestamptz not null,
    elapsed_seconds   integer                    -- confirmed_at - opened_at
);

-- If row level security is on, allow the server's role to read and insert, for example:
-- alter table rebooking_confirmation enable row level security;
-- create policy "server reads"   on rebooking_confirmation for select using (true);
-- create policy "server inserts" on rebooking_confirmation for insert with check (true);

-- Migration for a table created before documentation_line and notes existed (safe to run again):
alter table rebooking_confirmation add column if not exists documentation_line text;
alter table rebooking_confirmation add column if not exists notes jsonb not null default '[]'::jsonb;
notify pgrst, 'reload schema';
