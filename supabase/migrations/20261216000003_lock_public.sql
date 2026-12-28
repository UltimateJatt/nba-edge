-- Supabase exposes "public" over its web API. Nothing there should be readable without a login.
alter table public.schema_migrations enable row level security;
