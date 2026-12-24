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

O ensaio prospectivo de trinta consultas preservou MRR/nDCG com reranking,
mas não mostrou ganho e aumentou latência. A implementação, opção da CLI,
modelos e job de CI do experimento foram removidos. Somente as medições
históricas permanecem no acervo privado. Os rótulos vieram de inspeção do
assistente e foram congelados antes do ensaio; não são revisão humana
independente nem estimativa da população.

O avaliador agora registra MRR, nDCG, falsos aceites, p50/p95 e tamanho do contexto.
Rótulos cujo cartão sumiu ou mudou de commit ficam não comparáveis. Falhas em perguntas
negativas permanecem visíveis; não se ajusta um limiar e se reapresenta o mesmo conjunto
como validação independente. Ganho real no produto ainda exige tarefas pareadas.

Referências de projeto: [LlamaIndex](https://github.com/run-llama/llama_index)
para contexto pai limitado, [Haystack](https://github.com/deepset-ai/haystack) para fusão,
e [Ragas](https://github.com/vibrantlabsai/ragas) para avaliação separada. A implementação
é pequena e própria; esses frameworks não foram adicionados como dependências.


## Maturidade automática e cobertura dirigida

O coletor lê `data/research-targets.json` do acervo privado: até cem alvos com
`profile`, `pillar`, `source`, `paths` e `observed_at`. São referências públicas e
caminhos de implementação, não consultas derivadas dos textos privados. Alvos vencem
em trinta dias. Uma faixa de até doze fontes por rodada prioriza pilares sem cartões
frescos, respeitando cooldown, cotas, limite de fontes e triagem existente. Os caminhos
precisam existir na árvore e passar pelos filtros normais; o alvo não aprova a fonte.

Cada projeto recebe `library-health.json`: cobertura acumulada ainda válida, diversidade
de fontes e auditoria de texto/linha/hash contra os snapshots desta rodada. Cartões
com citação divergente ficam fora do índice de consulta, mas o registro da rejeição
permanece. Referências retidas de outra rodada são marcadas como não rechecadas agora;
ninguém declara verificação de um arquivo que não leu.

`library-task-questions.json` guarda até vinte perguntas por projeto ligadas a issues,
PRs ou commits reais do próprio consumidor. A coleta produz `library-task-evaluation.json`
com resultado, IDs e orçamento do contexto. Usa o modelo local quando disponível,
com modo lexical explícito como fallback. Perguntas reais sem rótulos não recebem
precisão/recall inventados; resultados inconclusivos e lacunas continuam visíveis.

O resultado inclui `diagnostic`: quantidade de cartões frescos no pilar, cartões que
contêm os identificadores exigidos e motivo de ausência (`no_fresh_references_in_pillar`,
`required_identifiers_missing`, `no_matching_passage` ou `context_budget_too_small`).
`unanswered_pillars` resume as frentes que precisam de mais evidência. Essa observação
só reprioriza alvos quando o digest do corpus ainda corresponde ao índice lido;
respeita o mesmo intervalo mínimo de atualização e os orçamentos existentes.

Até oito das 24 hipóteses por projeto reservam leitura semântica para as frentes
das tarefas configuradas, com diversidade de fontes, desde que já tenham trecho e
cumpram os gates técnicos. A reserva não dispensa a triagem. Caminhos sustentados
pelo código coletado no commit exato precedem os primeiros nomes de arquivo com
palavras relacionadas; testes, fixtures e formulários não servem como implementação.
Contextos novos usam o formato 3 para renovar a seleção na próxima coleta da fonte.

Na consulta, BM25 e embeddings ranqueiam passagens da fonte. Títulos gerados e metas
do projeto não fornecem evidência lexical para justificar uma resposta.

Essas são verificações automáticas de evidência e observações de recuperação. Não
substituem revisão humana independente nem demonstram ganho de programação por IA.
O ganho de tarefa continua sendo medido com pares executados e os respectivos traces,
mesma entrada/base, critérios e resultados, usando `library_eval.paired_outcomes`.
Sem pares reais, benefício permanece não medido; não se converte uma consulta em ganho.


O feedback aceita opcionalmente `trial`, com `pair_id`, `arm` (`baseline`/`assisted`),
`input_commit`, `input_digest`, `checks_digest`, `passed`, `elapsed_ms`, `tokens`
(opcional, nulo quando desconhecido) e `run_url` de execução GitHub Actions do consumidor.
Cada braço precisa de um run diferente, mesma entrada/base e mesmos critérios. Os
relatos entram no evento imutável existente. `library-task-outcomes.json` agrupa pares
sem atravessar projetos ou pilares; pares incompletos, conflitantes ou sem vínculo
não geram ganho. Métricas são relatos com vínculo validado, não prova independente de
execução ou causalidade; registros não substituem conferir a execução original.


A evidência de CI das fontes é lida no commit exato, em até três páginas de cem
checks. Uma página vazia com total maior continua incompleta; falhas de páginas
posteriores são preservadas. Fontes além desse limite permanecem sob revisão.
Essa leitura maior não executa CI nem converte ausência de evidência em sucesso.


## Licença e finalidade de uso

Licença existente não significa proibição. A política reconhece licenças de código
aberto para referências de pesquisa privada, com as condições registradas em cada
cartão. MIT/Apache/BSD/ISC, domínio público/Unlicense/CC0, MPL e famílias GPL/LGPL/AGPL
continuam distinguíveis; dependência, adaptação, distribuição e serviço de rede
precisam de um plano compatível com os termos aplicáveis. A biblioteca não licencia
um produto automaticamente, nem considera que um repositório privado elimina deveres.
Regras restritivas específicas, termos não identificados ou incompatíveis continuam
sob análise. Regras de referência não bloqueiam estudo de licenças abertas conhecidas.

Quando o GitHub informa NOASSERTION, `data/research-license-evidence.json` pode conter
até cinquenta avisos conferidos com repositório, caminho raiz, SHA256 e SPDX. O coletor
lê o arquivo no commit atual e exige bytes idênticos antes de usar essa identificação.
Uma licença alterada, aviso ausente ou hash divergente não ganha aprovação por nome.
Não se classifica uma licença procurando uma palavra isolada no texto. Avisos e
proveniência são preservados no acervo e no contexto de consulta; a revisão por arquivo
e dependência permanece necessária para incorporação e distribuição.

Referências primárias: [Unlicense](https://unlicense.org/),
[MPL 2.0](https://www.mozilla.org/en-US/MPL/2.0/),
[FAQ MPL](https://www.mozilla.org/en-US/MPL/2.0/FAQ/) e
[GPL 3.0](https://opensource.org/license/gpl-3-0).

## Acesso de agentes e avaliação reproduzível

O [guia de preparação para agentes](agent-readiness.md) documenta o gateway autenticado, o painel privado, manifestos de avaliação congelados e a verificação das execuções originais. Filtros da CLI continuam sem substituir autorização do provedor; use o gateway em processo isolado para credenciais limitadas por projeto e pilar.
