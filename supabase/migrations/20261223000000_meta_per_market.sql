-- Meta Ads por idioma: «meta» sigue siendo la conexión de los anuncios en portugués (lo ya guardado
-- no se toca) y «meta_es» es la de los anuncios en español (otra cuenta, página, Instagram y píxel).
alter table integration_credentials drop constraint integration_credentials_provider_check;
alter table integration_credentials add constraint integration_credentials_provider_check
  check (provider in ('meta', 'meta_es', 'hotmart'));
