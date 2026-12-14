-- Costo de IA por lote de anuncios y por página de ventas (antes solo por paquete).
-- El worker marca cada llamada con el lote o la página del job que la hizo.
alter table ai_usage
  add column batch_id uuid references ad_batches(id) on delete set null,
  add column page_id  uuid references sales_pages(id) on delete set null;

create index ai_usage_batch_idx on ai_usage (batch_id) where batch_id is not null;
create index ai_usage_page_idx on ai_usage (page_id) where page_id is not null;
