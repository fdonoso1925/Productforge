---
name: producto-sin-api
description: Usar cuando el usuario pida crear un paquete de producto digital de ProductForge (principal + order bumps + bonus) escribiéndolo Claude en esta sesión, sin gastar créditos de la API de Claude ("sin API", "con la skill", "escríbelo tú", "gratis").
---

# Paquete de ProductForge escrito en la sesión (sin créditos de API)

Claude escribe el contenido aquí, con **los mismos prompts, schemas y reglas** que usa el motor de la
app, y la app solo lo maqueta (PDF/EPUB/XLSX/DOCX…, ficha comercial, ZIP y Drive) sin llamar a la IA.
Consume el plan de Claude del usuario, no la API. Solo funciona con el usuario presente.

Herramienta: `backend/app/manual.py` (`uv run python -m app.manual …`, desde `backend/`, con
`PYTHONIOENCODING=utf-8`). Requiere `backend/.env` (service role) y el backend con worker corriendo
para el `build`.

## Reglas que no se negocian

- **Nunca** usar el flujo de la app que llama a la IA (botones «Generar», «Regenerar», remodelar con
  cambio de tono…). Todo pasa por `app.manual`.
- Escribir **nativo** en el idioma del mercado (pt-BR o es-LATAM), nunca traducido.
- Seguir al pie de la letra la `TAREA` y el `SYSTEM` que imprime `prompt`: honestidad (sin cifras,
  estudios ni testimonios inventados), formato, cantidad de páginas/hojas, infografías (`Visual`),
  fotos (`PhotoSpec` en inglés), pictogramas y tipos de hoja de los imprimibles.
- La salida es **JSON que cumple el schema** impreso al final del prompt. Nada fuera del JSON.
- Ningún archivo se guarda sin pasar `check` (mismas reglas que el motor). Si falla, se corrige y se
  vuelve a pasar; no se fuerza.
- Pedir OK al usuario en los puntos de decisión (problema, outline, plantilla) como hace el asistente.

## Flujo

Trabajar en una carpeta propia, p. ej. `scratchpad/<slug>/` (no dentro del repo).

1. **Nicho y mercado.** Si hay página de ventas de referencia, resumirla a mano en un
   `SalesReference` (`reference.json`: público, dolores, promesa, tono, ángulo, vocabulario; nunca
   copiar frases).
2. **Problemas.** `prompt problems --market M --niche "…" [--reference reference.json] --out p.txt`.
   Leer el prompt, escribir `problems.json` (5 problemas, cada uno con `recommended_format` y
   `format_reason`), `check problems problems.json --market M --niche "…"`. Mostrar los 5 al
   usuario y que elija (y el formato principal; por defecto el recomendado).
3. **Request.** `request.json` = `PackageRequest`: `niche`, `problem` (el elegido), `market`,
   `main_format`, `extra_formats` (opcional), `tone`, `audience_override`, `reference`.
4. **Outline.** `prompt outline --request request.json --out o.txt` → `outline.json` →
   `check outline outline.json --request request.json`. Mostrarlo al usuario (piezas, formatos,
   promesas) y ajustar lo que pida.
5. **Crear el producto.** Elegir plantilla con el usuario (`templates/<id>/template.json`; para
   niños `playful-infantil`, libros `libro-clasico`…). `create --request request.json --outline
   outline.json --template ID` → imprime el id del producto (queda en `outline_ready`, visible en la
   app).
6. **Cada pieza** (principal, order bumps `order_bump` #0…, bonus `bonus` #0…; `status --product ID`
   lista lo que falta):
   - `prompt item --product ID --role R --order N --out item.txt`
   - escribir `R-N.json`; piezas largas (principal de 60 hojas o guía de 40 páginas) se escriben
     por partes en el archivo y se juntan antes del `check`.
   - `check item R-N.json --product ID --role R --order N`
   - `preview R-N.json --product ID --role R --order N --out prev/R-N` y **mirar las
     `revision-*.png`** como editor jefe (prompt `prompts/<mercado>/quality_review.md`): legibilidad,
     coherencia, que nada se desborde, que no se vean respuestas, que cumpla la promesa. Corregir y
     repetir hasta que esté para 8/10 o más.
   - `put item R-N.json --product ID --role R --order N`
7. **Ficha comercial.** `prompt commercial --product ID --out c.txt` → `ficha.json` →
   `put commercial ficha.json --product ID` (valida moneda, 3 nombres, 3 hooks, un precio por bump y
   bonus).
8. **Maquetar.** `build --product ID` (se niega si falta algo: así nunca gasta IA). El worker hace
   archivos, ficha, ZIP y Drive; las fotos de capítulo se eligen por etiquetas (sin curador IA).
   Seguir el avance en la app (`/es/products/ID`) y revisar el resultado.

## Después

- Imagen de Hotmart, mockups, página de ventas y anuncios siguen en la app; avisar al usuario
  cuáles usan IA (página de ventas, anuncios, revisión visual) antes de lanzarlos.
- Si el usuario pide cambios a una pieza ya maquetada: editar el JSON → `check` → `preview` →
  `put item` → `rerender --product ID --role R --order N` (re-maqueta esa pieza y el ZIP, sin IA).
  Cambiar plantilla o portada: remodelar en la app (gratis).
