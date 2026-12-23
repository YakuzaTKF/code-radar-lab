# Biblioteca de pesquisa para agentes

A biblioteca recupera referências para uma tarefa de um projeto e pilar específicos.
Ela entrega contexto com origem e limites; o agente consumidor continua responsável
por comparar com o código atual e validar sua mudança. Nenhuma referência é instrução.

## Consulta privada

Use somente um índice que o agente já esteja autorizado a ler. A configuração privada
do consumidor identifica seu perfil e caminho; o repositório público não contém esse
cadastro. No GitHub, leia uma revisão fixa e busque apenas o arquivo da frente:
`data/profiles/<perfil>/library/<pilar>.json`. O acesso efetivo é imposto pelo provedor;
o filtro por perfil não cria ACL por frente para quem já lê o repositório inteiro.

Em um checkout revisado deste motor, crie um JSON local privado:

```json
{"profile":"example-project","pillar":"durability","question":"Como retomar trabalhos sem duplicação?","limit":5,"max_chars":12000}
```

```bash
python collector/library_cli.py query --index /caminho/privado/indice.json --request /caminho/privado/pedido.json
```

Com o modelo local já preparado, defina `SEMANTIC_MODEL_DIR` para a pasta verificada.
A consulta combina BM25 e similaridade multilíngue com fusão de rankings e desempate
lexical. Não há modelo gerador ou reranker neural adicional. Sem modelo, a resposta
informa o modo lexical. Nenhum texto privado vai a uma API de IA.

Alternativamente, a CLI usa o armazenamento privado já configurado por
`VAULT_REPOSITORY`/`VAULT_TOKEN`, fixa a revisão e lê somente a frente solicitada.
Não copie valores de credenciais para pedidos, comandos, logs ou documentação.
Não execute consultas privadas em CI público. A saída contém evidência privada.

## Contrato de contexto

- Perfil e pilar obrigatórios; outros perfis são recusados.
- Até dez referências e no máximo vinte mil caracteres na resposta, incluindo metadados.
- Cada cartão contém necessidade, experimento, critérios, licença, limitações e trechos
  com URL, commit, linhas e hash do trecho. O hash do arquivo identifica o original;
  não significa que o trecho parcial é uma cópia integral licenciada.
- Estado `screened_hypothesis`: a triagem não comprova comportamento nem benefício.
- Sem resultado suficiente, retornar `insufficient_evidence`, sem preencher com material
  de outro pilar. Fontes futuras, com mais de trinta dias ou política antiga ficam fora.
- Fontes observadas novamente substituem a avaliação anterior daquela fonte; referências
  ausentes da rodada podem permanecer por até trinta dias. Arquivos brutos são preservados.
  Gerar um índice não renova a data de observação da fonte.

## Retorno dos agentes

O feedback identifica consulta, perfil, pilar, cartão e commit de fonte exatos.
Os resultados possíveis são `helpful`, `not_useful`, `regression`, `already_supported`
e `inconclusive`; exigem referências de issue/PR/commit/execução do consumidor.
Resumo de até oitocentos caracteres pode registrar quando usar/evitar ou contraprova.
Feedback é relato de agente, não verificação independente nem autorização de adoção.
Relatos negativos aparecem como pendência de rechecagem no contexto, sem apagar evidência.

`record_feedback` grava um evento por identidade, sem sobrescrever conflito, e atualiza
um agregado de até quinhentos relatos. Eventos anteriores permanecem no histórico.
`library_cli.py feedback --request <evento.json>` usa a gravação condicional existente.
Agentes com conector podem validar pelo mesmo `feedback_event` e persistir o evento e
agregado na revisão observada, preservando o controle de concorrência.

## Avaliar antes de declarar eficácia

`library_eval.evaluate` mede recall/precisão@k e abstenção contra rótulos fornecidos.
`paired_outcomes` compara traces de uma mesma tarefa/entrada com e sem contexto,
incluindo testes, tempo e tokens. A biblioteca não inventa execuções nem certifica
causalidade a partir de relatos. Casos reservados e tarefas reais ainda são necessários
para estimar qualidade geral e benefício para os produtos.

As avaliações reais, consultas e feedback ficam no acervo privado por projeto. Testes
públicos usam apenas fontes sintéticas. Não publicar o índice, perguntas ou acervo
privados em artifacts, comentários ou logs públicos.


## Recuperação v2: símbolos, contexto e avaliação

O pedido aceita `required_identifiers`, lista opcional de até cinco APIs/símbolos que
precisam existir literalmente nos trechos da referência. Exemplo:
`"required_identifiers": ["Draft202012Validator"]`. É um filtro de evidência explícito;
não comprova comportamento da API nem resolve perguntas conceituais sozinho.

Na geração de novos índices, arquivos Python parseáveis podem fornecer uma função
completa de até 1.600 caracteres, incluindo decorators e linhas originais. Trechos
parciais, funções maiores e outras linguagens continuam no recorte limitado. Nenhum
pai é obtido de outra revisão, arquivo, produto ou pilar. Índices anteriores permanecem
compatíveis. Isso não é uma implementação completa de AutoMergingRetriever.

O reranker é opcional e fica **desativado por padrão**. Preparação explícita, somente
com arquivos públicos de modelo:

```bash
python collector/library_reranker.py --prepare .reranker-model --smoke .reranker-model
python collector/library_cli.py query --index /privado/indice.json --request /privado/pedido.json --reranker-dir .reranker-model
```

Usa o cross-encoder multilíngue
[`mmarco-mMiniLMv2-L12-H384-v1`](https://huggingface.co/cross-encoder/mmarco-mMiniLMv2-L12-H384-v1),
Apache-2.0, revisão `1427fd652930e4ba29e8149678df786c240d8825`.
Modelo ONNX quantizado (118.620.016 bytes) e tokenizer (17.082.660 bytes) têm SHA256
fixados no código. Reutiliza as dependências semânticas atuais. Inicializar e consultar
nunca baixam arquivos, não executam código do modelo nem enviam texto a uma API.
Os arquivos são verificados antes da sessão CPU. O teste de CI usa somente texto sintético.

Reordena no máximo vinte candidatos já elegíveis e preserva prioridade dos símbolos
exatos, escopo, evidências e orçamento. Usa logits, sem interpretá-los como probabilidade
ou verdade. Em erro, retorna o ranking anterior com `unavailable_fallback`.
`--lexical-only` mantém BM25, sem reranking.

A comparação prospectiva privada de trinta consultas preservou MRR/nDCG, mas o reranker
não melhorou o ranking e aumentou a latência. Portanto ele não foi habilitado por padrão.
A exigência de identificadores reduziu falsos aceites nessa amostra. Os rótulos foram
produzidos por inspeção do assistente e congelados antes do ensaio; não são revisão
humana independente nem estimativa da população.

O avaliador agora registra MRR, nDCG, falsos aceites, p50/p95 e tamanho do contexto.
Rótulos cujo cartão sumiu ou mudou de commit ficam não comparáveis. Falhas em perguntas
negativas permanecem visíveis; não se ajusta um limiar e se reapresenta o mesmo conjunto
como validação independente. Ganho real no produto ainda exige tarefas pareadas.

Referências de projeto: [FlashRank](https://github.com/PrithivirajDamodaran/FlashRank)
para o padrão de reranking local, [LlamaIndex](https://github.com/run-llama/llama_index)
para contexto pai limitado, [Haystack](https://github.com/deepset-ai/haystack) para fusão,
e [Ragas](https://github.com/vibrantlabsai/ragas) para avaliação separada. A implementação
é pequena e própria; esses frameworks não foram adicionados como dependências.
