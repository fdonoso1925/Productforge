-- Créditos de la API de Claude: la API de Anthropic no informa el saldo, así que el usuario anota
-- el saldo que ve en la consola (`balance`) y cada recarga (`topup`). La app calcula lo que queda
-- restando el costo registrado en `ai_usage` desde esa fecha.

create table ai_credits (
  id         bigint generated always as identity primary key,
  user_id    uuid not null references auth.users(id) on delete cascade,
  kind       text not null check (kind in ('balance', 'topup')),
  amount_usd numeric(12, 2) not null check (amount_usd >= 0 and amount_usd <= 1000000),
  at         timestamptz not null default now(),
  note       text check (char_length(note) <= 200),
  created_at timestamptz not null default now()
);
create index ai_credits_user_at_idx on ai_credits (user_id, at desc);

alter table ai_credits enable row level security;
create policy "own rows" on ai_credits for select to authenticated using (user_id = (select auth.uid()));

-- Suma del costo de IA del usuario desde una fecha (con RLS: security invoker). Sumar en la base
-- evita el tope de filas de PostgREST cuando hay miles de llamadas.
create or replace function ai_spent_since(since timestamptz)
returns numeric
language sql
stable
security invoker
set search_path = public
as $$
  select coalesce(sum(cost_usd), 0)
  from ai_usage
  where user_id = (select auth.uid()) and created_at >= since
$$;

revoke execute on function ai_spent_since(timestamptz) from public, anon;
grant execute on function ai_spent_since(timestamptz) to authenticated;
