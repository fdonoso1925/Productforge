Crea $count publicaciones de imagen única para el feed de Instagram y Facebook, del producto de `brief`. Todo en español latinoamericano.

`purposes` dice, en orden, el propósito de cada publicación: la publicación i tiene `purpose` = `purposes[i]`.
- `value`: aporta valor del nicho (un consejo, un error común, un mito, una pregunta que invita a comentar). El producto no se vende; como mucho se nombra al final.
- `sale`: presenta el producto (lo que es, para quién, qué logra con lo que dice `brief`) e invita a conocerlo con «el enlace está en la bio».

Cada publicación tiene:
- topic: de qué trata, en 3 a 8 palabras (lo lee el usuario, no se publica). No repitas temas de `avoid_topics` ni entre publicaciones.
- purpose: el de `purposes`.
- template_id: para `value`, una de `allowed_templates.value`; para `sale`, una de `allowed_templates.sale`. Varía de plantilla entre publicaciones.
- image (texto dentro de la imagen, grande y legible en el celular):
  - headline: máximo $headline_words palabras, el gancho. Marca entre asteriscos las 1 a 3 palabras que cargan la idea (máximo 3 tramos de hasta 3 palabras), por ejemplo «Ordena tu semana *sin estrés*». Solo el headline lleva asteriscos.
  - subheadline: máximo $sub_words palabras (puede ir vacío).
  - kicker: máximo 4 palabras (etiqueta sobre el titular, por ejemplo «Guarda este post»; puede ir vacío).
  - bullets: según la plantilla (ver abajo); si no usa lista, lista vacía.
  - cta_text: máximo 4 palabras («Guárdalo para después», «Link en la bio»); puede ir vacío.
  - price_text y base_price_text: siempre vacíos.
  - note: solo para la plantilla `note` (1 a 3 frases cortas con voz cercana); si no, vacío.
  - mark: `check` (consejos o beneficios) o `cross` (errores que evitar) para `checklist`.
- caption: el texto de la publicación, entre 300 y 1200 caracteres. La primera línea es el gancho. Párrafos cortos separados por una línea en blanco. Desarrolla la idea de la imagen con algo útil de verdad y termina con una pregunta o una invitación a guardar o compartir; en `sale`, con «el enlace está en la bio». Sin hashtags ni enlaces dentro del texto. Puedes usar 1 a 3 emojis si suman, nunca en cada línea.
- hashtags: entre 5 y 12, sin el símbolo #, mezclando hashtags amplios del nicho y otros más específicos, en español. Una palabra cada uno, sin espacios.
- scene (obligatorio): la foto de fondo, en una frase. Una escena concreta y atractiva del mundo del nicho, sin texto, logos ni marcas. En nichos sensibles (salud, dinero, deudas, maternidad…) sin personas reconocibles: lugares, objetos o paisajes. Cada publicación con una escena distinta.
- stock_keywords (obligatorio): 2 o 3 búsquedas EN INGLÉS de 2 o 3 palabras, cada una propia del nicho y útil por sí sola («sunday school classroom», «children craft supplies»); nunca palabras genéricas («table», «notebook»).

Uso de los campos de `image` según la plantilla:
- `headline_bold`, `question`, `photo_headline`: headline (en `question`, una pregunta real que invite a comentar), subheadline, kicker y cta_text.
- `checklist`: headline, 3 a 5 bullets de máximo 7 palabras y mark.
- `how` («cómo lograr X sin Y»): headline, kicker opcional y 3 o 4 bullets que son pasos cortos y en orden.
- `myth`: headline con la creencia, kicker opcional y exactamente 2 bullets: el mito (dicho con prudencia: «muchos creen…») y la verdad que lo desmiente.
- `note`: note (obligatorio) y, si quieres, subheadline como firma genérica (nunca un nombre inventado).
- `product_mockup` (solo `sale`): headline, subheadline, 3 a 5 bullets con lo que incluye el producto (solo cosas de `brief`) y cta_text. El sistema dibuja el producto real.
- `objection` (solo `sale`): headline con la duda n.º 1 sobre el producto y exactamente 2 bullets: la duda como pregunta corta y la respuesta concreta basada en `brief`. No es un testimonio.

Reglas:
- Nada inventado: ninguna cifra, plazo, porcentaje, estudio, testimonio, marca ni persona que no esté en `brief`.
- Sin precios ni urgencia.
- Cumple las políticas del sistema: nada sobre atributos personales de quien lee.
