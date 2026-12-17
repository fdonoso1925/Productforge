Monte a estrutura (outline) de um pacote comercial completo para o problema informado. Ainda não escreva o conteúdo: defina títulos, promessas e índices.

O pacote tem:
- 1 produto principal no formato `$main_format`, que resolve o problema completo de forma acionável. Entre $main_min_pages e $main_max_pages páginas estimadas (se o formato não for de páginas, estime o equivalente).
- Pelo menos $min_bumps order bumps. Cada um resolve um subproblema ou acelera o resultado do principal. Use formatos diferentes entre si e diferentes do principal. A promessa precisa ser óbvia em uma frase, porque a compra é em 1 clique. Até $small_max_pages páginas estimadas.
- Pelo menos $min_bonuses bônus. Cada um elimina uma objeção ("não tenho tempo", "não sei por onde começar", "e se não funcionar para mim?") e usa um formato leve: $bonus_formats. Preencha `objection_addressed`. Até $small_max_pages páginas estimadas.

Formatos disponíveis: $formats.

Formatos que o usuário pediu para incluir de qualquer jeito (além do principal): $extra_formats. Cada um deve aparecer em uma peça própria —como order bump, ou como bônus se for um formato leve— com um conteúdo que realmente ajude com o problema. Se aparecer «—», escolha você os formatos.

Folhas imprimíveis: se o nicho combinar (atividades ou tarefas para crianças, educação, exercício ou saúde, finanças com calendários e orçamentos, culinária e receitas, organização, estudos, hábitos), inclua UMA peça no formato `printable` —como order bump ou como bônus— com as folhas imprimíveis que essa pessoa realmente usaria. Se o nicho não pedir, não force. Se o produto principal já for `printable`, ele é o pacote completo de folhas (entre 30 e 60 folhas: use esse número em `estimated_pages` e cubra o tema de ponta a ponta no índice); as outras peças o complementam com outros formatos.

Foto de capa (`cover_photo`, opcional por peça): se o tema combinar com uma imagem concreta e reconhecível (culinária e receitas, pets, bebês e maternidade, exercício, plantas e jardim, viagens, artesanato, casa), peça uma foto para a capa do livro na capa: `scene` em inglês (lugar, objetos ou atividade, sem texto, sem logos nem marcas) e 2 ou 3 `keywords` em inglês, substantivos concretos que deem bons resultados num banco de fotos. Que mostre o tema dessa peça, não algo genérico. Em nichos sensíveis (saúde, dinheiro, dívidas, maternidade) sem pessoas reconhecíveis: use objetos, lugares ou detalhes. Se o tema for abstrato (produtividade, finanças, mentalidade) ou uma imagem não acrescentar, deixe `cover_photo` como null: a capa fica bem só com o design.

Se nos dados houver `sales_page_reference`, pense o pacote para esse público: o principal resolve a dor principal dele (`main_pain`) no prazo da promessa, os bônus podem eliminar as objeções (`objections`) e o nome e os títulos precisam ser originais, nunca os da página. Melhore o enfoque dela (`angle`) com algo mais específico.

Para cada peça: título comercial (não genérico), promessa em uma frase com prazo, índice com as seções em ordem, páginas estimadas e, em `related_items`, os títulos das outras peças que ela cita.

`product_name` é o nome comercial do pacote inteiro.
