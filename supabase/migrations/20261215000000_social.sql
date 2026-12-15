-- Redes sociales: publicaciones orgánicas (imagen, carrusel y reel) para Instagram y la página de
-- Facebook, generadas desde un producto. La IA escribe, la app compone, el usuario aprueba y recién
-- entonces se publica (ahora o a la hora que elija). Nada se sube sin su OK.

create table social_sets (
  id          uuid primary key default gen_random_uuid(),
  user_id     uuid not null references auth.users(id) on delete cascade,
  product_id  uuid not null references products(id) on delete cascade,
  market      market_t not null,
  template_id text not null,                 -- paleta y tipografías (las del producto)
  title       text not null,
  link_url    text,                          -- enlace de compra (https) para las de venta
  brief       jsonb not null,                -- hechos del producto (los mismos de los anuncios)
  counts      jsonb not null,                -- {image, carousel, reel}
  status      text not null default 'planning'
              check (status in ('planning', 'review', 'error')),
  error       text,
  created_at  timestamptz not null default now(),
  updated_at  timestamptz not null default now()
);
create index social_sets_user_idx on social_sets (user_id, created_at desc);
create trigger social_sets_updated before update on social_sets
  for each row execute function set_updated_at();

create table social_posts (
  id            uuid primary key default gen_random_uuid(),
  set_id        uuid not null references social_sets(id) on delete cascade,
  user_id       uuid not null references auth.users(id) on delete cascade,
  product_id    uuid not null references products(id) on delete cascade,
  kind          text not null check (kind in ('image', 'carousel', 'reel')),
  purpose       text not null check (purpose in ('value', 'sale')),
  topic         text not null default '',
  content       jsonb not null,              -- textos de la imagen, láminas o guion del reel
  caption       text not null default '',
  hashtags      jsonb not null default '[]',
  policy_status text check (policy_status in ('green', 'yellow', 'red')),
  policy_notes  jsonb,
  status        text not null default 'planned'
                check (status in ('planned', 'rendering', 'review', 'approved', 'scheduled',
                                  'publishing', 'published', 'partial', 'error', 'discarded')),
  media         jsonb not null default '{}', -- rutas en Storage: {images: [...], video, thumb}
  targets       jsonb not null default '{"instagram": true, "facebook": true}',
  scheduled_at  timestamptz,                 -- nulo = publicar al aprobar
  published     jsonb not null default '{}', -- por red: {id, permalink, at, error, container}
  error         text,
  created_at    timestamptz not null default now(),
  updated_at    timestamptz not null default now()
);
create index social_posts_set_idx on social_posts (set_id, created_at);
create index social_posts_due_idx on social_posts (scheduled_at) where status = 'scheduled';
create trigger social_posts_updated before update on social_posts
  for each row execute function set_updated_at();

alter table jobs add column social_set_id uuid references social_sets(id) on delete cascade;
alter table jobs drop constraint jobs_target_check;
alter table jobs add constraint jobs_target_check check (
  product_id is not null or batch_id is not null or page_id is not null
  or social_set_id is not null
);
alter table jobs drop constraint jobs_kind_check;
alter table jobs add constraint jobs_kind_check check (
  kind in ('generate', 'regenerate_item', 'remodel', 'duplicate_market', 'upload',
           'ad_plan', 'ad_render', 'ad_drive', 'ad_iterate', 'ad_meta_publish', 'ad_meta_sync',
           'page_generate', 'ad_video', 'social_plan', 'social_render', 'social_publish')
);

-- Como el resto de tablas de usuario: solo lectura de lo propio; las escrituras van por el backend.
alter table social_sets enable row level security;
create policy "own rows" on social_sets for select to authenticated using (user_id = (select auth.uid()));
alter table social_posts enable row level security;
create policy "own rows" on social_posts for select to authenticated using (user_id = (select auth.uid()));
