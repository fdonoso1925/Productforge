Crie $count posts de imagem única para o feed do Instagram e do Facebook, do produto de `brief`. Tudo em português do Brasil.

`purposes` diz, em ordem, o propósito de cada post: o post i tem `purpose` = `purposes[i]`.
- `value`: entrega valor do nicho (uma dica, um erro comum, um mito, uma pergunta que convida a comentar). O produto não é vendido; no máximo é citado no final.
- `sale`: apresenta o produto (o que é, para quem, o que ele resolve com o que diz `brief`) e convida a conhecê-lo com «o link está na bio».

Cada post tem:
- topic: do que se trata, em 3 a 8 palavras (é para o usuário, não é publicado). Não repita temas de `avoid_topics` nem entre posts.
- purpose: o de `purposes`.
- template_id: para `value`, um de `allowed_templates.value`; para `sale`, um de `allowed_templates.sale`. Varie o modelo entre os posts.
- image (texto dentro da imagem, grande e legível no celular):
  - headline: no máximo $headline_words palavras, o gancho. Marque entre asteriscos as 1 a 3 palavras que carregam a ideia (no máximo 3 trechos de até 3 palavras), por exemplo «Organize sua semana *sem estresse*». Só o headline leva asteriscos.
  - subheadline: no máximo $sub_words palavras (pode ficar vazio).
  - kicker: no máximo 4 palavras (etiqueta acima do título, por exemplo «Salve este post»; pode ficar vazio).
  - bullets: conforme o modelo (veja abaixo); se não usa lista, lista vazia.
  - cta_text: no máximo 4 palavras («Salve para depois», «Link na bio»); pode ficar vazio.
  - price_text e base_price_text: sempre vazios.
  - note: só para o modelo `note` (1 a 3 frases curtas com voz próxima); senão, vazio.
  - mark: `check` (dicas ou benefícios) ou `cross` (erros a evitar) para `checklist`.
- caption: o texto do post, entre 300 e 1200 caracteres. A primeira linha é o gancho. Parágrafos curtos separados por uma linha em branco. Desenvolva a ideia da imagem com algo realmente útil e termine com uma pergunta ou um convite para salvar ou compartilhar; em `sale`, com «o link está na bio». Sem hashtags nem links dentro do texto. Pode usar 1 a 3 emojis se somarem, nunca em cada linha.
- hashtags: entre 5 e 12, sem o símbolo #, misturando hashtags amplas do nicho e outras mais específicas, em português. Uma palavra cada, sem espaços.
- scene (obrigatório): a foto de fundo, em uma frase. Uma cena concreta e atraente do universo do nicho, sem texto, logos nem marcas. Em nichos sensíveis (saúde, dinheiro, dívidas, maternidade…) sem pessoas reconhecíveis: lugares, objetos ou paisagens. Cada post com uma cena diferente.
- stock_keywords (obrigatório): 2 ou 3 buscas EM INGLÊS de 2 ou 3 palavras, cada uma própria do nicho e útil sozinha («sunday school classroom», «children craft supplies»); nunca palavras genéricas («table», «notebook»).

Uso dos campos de `image` conforme o modelo:
- `headline_bold`, `question`, `photo_headline`: headline (em `question`, uma pergunta real que convide a comentar), subheadline, kicker e cta_text.
- `checklist`: headline, 3 a 5 bullets de no máximo 7 palavras e mark.
- `how` («como conseguir X sem Y»): headline, kicker opcional e 3 ou 4 bullets que são passos curtos e em ordem.
- `myth`: headline com a crença, kicker opcional e exatamente 2 bullets: o mito (dito com prudência: «muitos acham…») e a verdade que o desmente.
- `note`: note (obrigatório) e, se quiser, subheadline como assinatura genérica (nunca um nome inventado).
- `product_mockup` (só `sale`): headline, subheadline, 3 a 5 bullets com o que o produto inclui (só coisas de `brief`) e cta_text. O sistema desenha o produto real.
- `objection` (só `sale`): headline com a dúvida n.º 1 sobre o produto e exatamente 2 bullets: a dúvida como pergunta curta e a resposta concreta baseada em `brief`. Não é um depoimento.

Regras:
- Nada inventado: nenhum número, prazo, porcentagem, estudo, depoimento, marca nem pessoa que não esteja em `brief`.
- Sem preços nem urgência.
- Cumpra as políticas do sistema: nada sobre atributos pessoais de quem lê.
