# Code Radar Lab

> Versão 2: a [pesquisa da operação](operation-research.md) amplia assuntos e mecanismos,
> distribui a coleta entre frentes e acrescenta pacotes direcionados de até oito
> arquivos e 48 mil caracteres. O modo padrão de quatro arquivos continua disponível.

Minerador de referências técnicas com **Python padrão e GitHub Actions**. Busca projetos públicos, verifica sinais de qualidade e monta contexto compacto de arquivos úteis. Código público; destinos, perfis reais, resultados e histórico de pesquisa ficam em um armazém privado separado.

## O que já faz

- Descobre por cinco assuntos genéricos: mineração/contexto, agentes/memória, navegador/desktop, mídia e qualidade web. `config/catalog.json` inclui as referências iniciais e buscas com limites mínimos de popularidade; stars apenas reduzem ruído.
- Pesquisa além das fontes iniciais. Até 500 fontes por rodada, três consultas de análise simultâneas, orçamento de até 1.000 tentativas HTTP à API e até 96 pacotes de contexto. Cada chamada pode fazer até três tentativas curtas para erros transitórios.
- Identifica cada análise pelo commit. Com estado privado configurado, reaproveita a árvore e o contexto de fontes sem mudança; atualiza metadados e check-runs. Resultados descobertos além do orçamento ficam adiados, sem afirmar cobertura total.
- Separa licença, arquivo de licença, relevância, atividade, caminhos de testes e resultados declarados de CI. Falha de CI observada exige revisão. O coletor não executa testes dos projetos minerados.
- Seleciona até quatro arquivos de código e tenta incluir um teste. Exclui symlinks, builds, assets e binários; registra limites, arquivos ignorados e padrões de credenciais. Esse filtro não equivale a uma varredura completa de segredos.
- Gera contexto JSON por fonte, com caminhos, símbolos, trechos, origem, commit e hashes. Até 30 mil caracteres por fonte e oito mil por arquivo; estimativa de tokens por caracteres, explicitamente aproximada. Não remove comentários nem usa Tree-sitter.
- Reclassifica as fontes para cada perfil privado e salva filas separadas por consumidor, em um único commit no armazém. Fontes que falharam preservam seu estado anterior, mas não aparecem como análise fresca. Descobertas de páginas anteriores continuam na fila de atualização, em vez de sumirem na busca seguinte.

Veja [Referências técnicas](references.md) para os arquivos de Repomix, Gitingest, PyDriller, Perceval e Scorecard que orientaram as decisões. O código do coletor é próprio; essas ferramentas não são instaladas no runner.

## Execução pública, resultados privados

O workflow `Discover and package public sources` roda no runner padrão Ubuntu do repositório público, a cada 15 minutos e por execução manual. Ele publica **apenas contagens agregadas** no resumo. Não cria artifacts, issues, releases ou commits públicos com dados coletados. Arquivos temporários são removidos ao final.

Para persistência, configure estes **Actions secrets** no coletor:

| Secret | Valor e escopo |
| --- | --- |
| `VAULT_REPOSITORY` | `owner/repository` do armazém privado; não coloque o destino no YAML público |
| `VAULT_TOKEN` | Token com Contents: read/write restrito somente ao armazém, ou token equivalente de GitHub App |

O `GITHUB_TOKEN` do runner consulta apenas fontes públicas. A credencial do armazém é usada pelo cliente de persistência; não é fornecida aos projetos minerados. O armazém deve ser privado e conter `profiles.json`, no formato de `config/profiles.example.json`. O campo opcional `target_repository` documenta o consumidor, sem conceder acesso ou escrever nele.

Sem os secrets, a execução manual pode fazer uma pesquisa de verificação: gera contagens e descarta resultados temporários. **Ela não salva no armazém nem faz análise incremental entre rodadas.** O agendamento a cada quinze minutos exige persistência e termina com erro se ela não estiver configurada; nunca informa uma gravação que não ocorreu.

Os workflows que recebem a credencial executam apenas no branch padrão, por `schedule` ou `workflow_dispatch`; não executam em PRs. Alterações no código e nos workflows desse branch precisam de revisão por quem administra o coletor.

## Rodar e testar

Requer Python 3.10+; não há instalação de pacotes Python.

```sh
PYTHONPATH=collector python3 -B -m unittest discover -s tests -v
python3 -B collector/harvest.py --catalog config/catalog.json --out /private/survey --max-repos 500 --pack-limit 96 --api-budget 1000 --search-size 100
```

`GH_TOKEN` é recomendado para limites de API. Para exigir persistência use `--require-storage`. Não passe credenciais em argumentos nem arquivos versionados. `vault_store.py` salva apenas JSON sob `data/`; não altera configuração, código ou workflows no armazém. Conflitos de atualização são rejeitados sem forçar o histórico.

## Exportar uma seleção para revisão

```sh
python3 collector/radar.py export --repo owner/source --commit COMMIT_SHA_COMPLETO --path src/example.py --out /private/bundles/selection-001
```

A exportação é explícita e inclui arquivos de licença/notices da raiz com proveniência. Contextos compactos contêm trechos e podem truncar uma licença longa: são referências para análise, não um bundle pronto para redistribuição. Verifique cabeçalhos, dependências e licenças por arquivo antes de incorporar qualquer trecho.

O comando legado `radar.py collect` continua disponível para configurações privadas; `harvest.py` é o motor do workflow público.

## Modelo híbrido

Cada proposta deve indicar uma opção: dependência consolidada, adaptação licenciada ou implementação própria inspirada no conceito. Registre dor atendida, origem, compatibilidade, custo de manutenção e teste de aceite. Pontuação, popularidade e presença de testes não provam utilidade nem segurança. A integração nos consumidores permanece uma mudança revisável.

## Hacker News

O complemento usa a API pública oficial do Hacker News, sem token ou assinatura.
`hacker_news.enabled` no catálogo controla a coleta; está ativo no catálogo público e
inativo no exemplo genérico. O fluxo principal `harvest.py` e o comando legado
`radar.py collect` usam o mesmo adaptador em `community.py`.

Por execução, consulta `showstories.json` e inspeciona no máximo 30 IDs por amostra rotativa:
até 31 requisições anônimas (menos com cache), sem retries, com timeout de 5 segundos e resposta de até
1 MB por requisição. Esse orçamento é separado da API do GitHub, cujos limites não
mudam. Não percorre comentários, links externos ou todo o histórico do Hacker News. Mantém até 300 observações por sete dias e reconfere itens após seis horas.
Somente histórias dos últimos sete dias, com link HTTPS direto para um repositório
GitHub e pelo menos dois termos de um mecanismo técnico, viram pistas de pesquisa.
Não há filtro por popularidade nem envio de objetivos privados a uma busca externa.

Guarda IDs, links e datas, sem textos de posts, comentários ou perfis. No fluxo principal,
as pistas entram na descoberta exploratória dentro dos limites existentes; o código,
a licença e a relevância ainda precisam passar pela triagem normal. No comando legado,
o complemento gera apenas `hacker-news-signals.json`, sem incorporar essas pistas à busca.
O acervo privado recebe `data/hacker-news-signals.json`; o catálogo registra status,
cobertura, requisições e contagens. Falhas do complemento geram avisos e não interrompem
a coleta GitHub. Dados anteriores de sinais são preservados quando a API está indisponível.
As pistas manuais têm prioridade no limite combinado de 30. Origens fora das três suportadas
são ignoradas na leitura, sem apagar ou reescrever o arquivo privado de entrada.

O feed é uma amostra limitada: ausência de pistas não comprova ausência de projetos úteis.
Posts são referências para investigação; não comprovam alegações técnicas nem autorizam integração.
Os testes offline usam fixtures; a disponibilidade da API não é garantida pelo código.

## Documentação oficial

- [GitHub Actions: cobrança e uso](https://docs.github.com/en/actions/concepts/billing-and-usage)
- [GitHub Actions: escopo do GITHUB_TOKEN](https://docs.github.com/en/actions/concepts/security/github_token)
- [GitHub API: check-runs](https://docs.github.com/en/rest/checks/runs#list-check-runs-for-a-git-reference)
- [Hacker News: API pública oficial](https://github.com/HackerNews/API)


## Coleta contínua e histórico

A rotina verifica a cota nos minutos 13, 28, 43 e 58 de cada hora. Sem cota suficiente, sai sem substituir os dados salvos. O limite efetivo é a cota primária disponível do token do GitHub, consultada ao iniciar, com até 225 tentativas HTTP por rodada automática, incluindo retries; execução manual permite escolher até mil. As buscas sempre incluem a primeira página e, quando há resultados suficientes, acrescentam uma página rotativa válida. Usam o limite separado informado pelo GitHub, com espaçamento entre chamadas; o total de chamadas pode incluir também buscas e a consulta gratuita de cota. Não há uma franquia diária fixa configurada: as cotas são por hora. A coleta usa até 100 resultados por consulta e alterna páginas por hora. Referências revisitadas há menos de uma hora não tomam a frente de fontes ainda não analisadas. Fontes novas e antigas entram numa fila preservada; lotes de 15 análises alternam com até quatro novos contextos, evitando gastar toda a cota só em metadados. O motor continua enquanto houver trabalho elegível e cota. Guardas de 500 fontes e 96 seleções de contexto limitam memória e execução; não são promessas de volume. O GitHub pode atrasar ou omitir agendamentos.

Quando a cota acaba, o trabalho restante é adiado explicitamente, sem tentar furar o limite nem transformar o adiamento em erro de fonte. Pacotes interrompidos por cota não são apresentados como completos. As três sugestões para o proprietário permanecem separadas do volume coletado. Não há expansão de credenciais, serviços pagos ou execução de código minerado.

Árvores grandes ou truncadas recebem leitura por subárvores, limitada a 24 chamadas extras e 16 mil entradas por fonte. Essa amostra é marcada como parcial e exige revisão; não vira aprovação automática. Repositórios confirmados como vazios por metadados e erro 409 ficam sete dias em espera. Outros conflitos continuam sendo erros.

As evidências comprimidas ficam por fonte e commit em `data/sources/`. O catálogo privado usa formato 3 e `context_pack_references` para apontar a essas evidências, evitando duplicar os textos. O cache de trabalho preserva até 1,4 MB de árvores/contextos e uma fila limitada de referências recentes; a limpeza do cache não apaga os arquivos históricos. `data/runs/<dia>/<execução>-<tentativa>.json` guarda a fila descoberta, as fontes analisadas, referências aos arquivos, sugestões e limitações de cada rodada. `data/collection-metrics.json` soma os últimos 90 dias de observações. Saídas maiores usam lotes de armazenamento dentro dos limites, e o estado da rodada é atualizado por último.

## Conhecimento versionado, saúde e recuperação

O coletor agora constrói um grafo privado de projetos, pilares, problemas, mecanismos,
hipóteses e evidências. A fila favorece fontes inéditas, cobertura baixa e decisões
explícitas de estudo, preservando a reserva de exploração. Rejeições continuam
restritas ao mecanismo e commit observados, com validade; a coleta não transforma
uma hipótese em adoção aprovada.

Cada atualização da memória cria um snapshot em
`data/knowledge/snapshots/<sha256>.json`. O snapshot contém o grafo, as decisões,
protocolos de experimento e a revisão exata do armazém que ancora suas evidências.
O coletor persiste o estado anterior antes da primeira atualização, verifica o novo
snapshot após gravá-lo e só então troca `data/knowledge/current.json` atomicamente,
com comparação de revisão e sem forçar histórico. Uma interrupção mantém o ponteiro
anterior. Artefatos de coleta em vários lotes podem existir antes da promoção;
leitores da memória devem resolver a geração ativa e sua `vault_revision`.

Esses snapshots são **append-only por política do aplicativo e verificáveis por
hash**, com histórico Git. Não são armazenamento WORM: um administrador com acesso
ao repositório ainda pode alterar ou apagar o histórico. Não há backup em outro
provedor nem promessa de recuperação se o próprio repositório inteiro desaparecer.
Não se alteram credenciais ou permissões para implementar esta política.

Validação estrutural não significa qualidade semântica. `approved` só muda por uma
revisão explícita. Uma geração estruturalmente corrompida usa a aprovada ou a anterior
válida e exige restauração antes de aprender novamente. Poluição semântica que
preserve o esquema exige identificação e reversão explícitas; não é detectável só
por hash. Sem checkpoint recuperável, o sistema falha de modo fechado.

Com as credenciais já configuradas, as operações são:

```sh
python3 -B collector/research_admin.py status
python3 -B collector/research_admin.py drill
python3 -B collector/research_admin.py restore --expected-active ID_ATUAL
python3 -B collector/research_admin.py restore --snapshot ID_DESTINO --expected-active ID_ATUAL
python3 -B collector/research_admin.py approve --snapshot ID_REVISADO --expected-active ID_ATUAL
```

A restauração troca somente a geração ativa; não reseta a branch nem apaga coletas.
O tempo depende da API; nenhum RTO de segundos é garantido sem medição em produção.
`KnowledgeStore.read_evidence()` lê a evidência na revisão Git preservada, mesmo que
um arquivo de mesmo caminho tenha mudado depois.

O workflow `Research health and recovery watchdog` tem agenda independente a cada
15 minutos. Ele detecta ausência de heartbeat por 90 minutos, execução presa por
30 minutos, falha recente, acervo sem gravação por três horas (exceto espera de cota),
queda de rendimento e problemas de integridade. Confere separadamente o último evento `schedule`: ausência de evento ou mais de 45 minutos sem disparo automático gera alerta, mesmo após coleta manual bem-sucedida ou espera de cota. Revalida a leitura de um checkpoint
em memória sem mover o ponteiro. Grava detalhes privados em `data/monitor-status.json`
e termina com erro se houver alertas; os logs públicos têm apenas contagens. As
notificações de workflow dependem das preferências de Actions da conta; não foi
configurado envio externo de e-mail/Slack. Se o próprio GitHub não disparar os dois
agendamentos, este watchdog também pode atrasar: não é um monitor externo independente.

As sugestões recebem revisão crítica determinística, alternativas quando observadas
e protocolos de experimento. Isso não é revisão semântica por um modelo. O avaliador
`research_lab.py` executa apenas funções próprias, em processo separado com limites
de tempo/memória, recebendo JSON: verifica perda/duplicação, trabalho limitado e
contratos de entrada. Nunca executa código minerado e não comprova benefício por
passar em fixtures sintéticas. Experimentos com implementações reais ficam preparados
para revisão de fonte, licença, isolamento e comparação com baseline. Não são
executados automaticamente pelo coletor.

O workflow manual `Knowledge checkpoint controls` oferece as operações de manutenção
sem transportar credenciais para outro computador. `restore` e `approve` exigem o
ID exato da geração ativa; uma atualização concorrente faz a operação falhar sem
sobrescrever a memória. O comando `drill` é somente leitura e não reverte a geração
ativa. Os IDs são hashes de conteúdo; dados e perfis continuam no armazém privado.

Após qualquer restauração, `learning_paused` fica ativo: as coletas continuam
salvando evidências, mas a memória restaurada não é reaprendida automaticamente.
Isso evita repetir a contaminação na rodada seguinte. O monitor sinaliza a pausa.
Depois de corrigir a causa, `resume --expected-active ID_ATUAL` libera novas gerações;
a operação também está disponível no workflow manual. Aprovar um checkpoint não
retira essa pausa. A coleta usa as decisões do checkpoint durante a pausa.

## Filtro de relevância semântica e quarentena

A promoção de sugestões usa agora embeddings multilíngues locais, com
[paraphrase-multilingual-MiniLM-L12-v2](https://huggingface.co/sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2),
revisão `a3ded7f4d0d725c6fc251504622d65b2516a3aa1`, licença Apache-2.0.
A inferência usa ONNX quantizado em CPU e tokenização/mean pooling conforme o modelo.
Pesos e tokenizer são conferidos por SHA-256 antes de carregar. Não se baixa código
Python do modelo, não se executa código minerado, não há API de IA paga e os textos
privados não são enviados ao Hugging Face: só os arquivos públicos do modelo são
baixados. O cache de Actions contém exclusivamente esses arquivos públicos.

O filtro compara trechos reais de implementação com os objetivos/critérios do pilar
e com a pergunta do mecanismo. O texto da sugestão gerada não é usado como evidência
para pontuar a própria sugestão. Commit incompatível, código insuficiente, falta de
CI/licença, restrição a referência e texto com instruções suspeitas impedem promoção.
Implementações quase idênticas na mesma frente são sinalizadas como repetição.
Os limiares iniciais são 0,28 para necessidade e 0,30 para mecanismo; são parâmetros
conservadores experimentais, **não probabilidades nem precisão medida em produção**.
Similaridade não demonstra causalidade, correção, ausência de vulnerabilidades ou
benefício; continua necessária revisão semântica crítica e teste de aceite real.

O material bruto continua preservado. `data/research-opportunities-raw.json` mantém
as propostas antes da triagem e `data/semantic-review.json` registra pontuações e
motivos de quarentena. A saída curta e os novos experimentos recebem apenas ideias
triadas. Hipóteses antigas sem triagem ficam rotuladas como em quarentena na geração
seguinte; consumidores do grafo devem ignorá-las para recomendar ações. O filtro
pode produzir zero sugestões e pode gerar falsos negativos. Até 200 cartões são
triados por rodada; excedentes ficam adiados em quarentena, sem aprovação implícita.

Se o modelo falhar, a coleta continua salvando os dados públicos no acervo privado,
mas não libera sugestões brutas nem promove uma nova memória. A rodada termina com
falha visível e o watchdog sinaliza indisponibilidade. O preparo do modelo ocorre
sem as credenciais do acervo; os testes offline seguem usando apenas a biblioteca
padrão. O teste bilíngue com o modelo real verifica três distinções conhecidas e não
é um benchmark de utilidade das descobertas.

O armazenamento tenta novamente apenas leituras com falhas transitórias. Escritas
com resposta perdida são reconciliadas pela identidade exata do commit, sem repetir
o PATCH ou forçar histórico. Falha de rede é distinta de integridade: indisponibilidade
não dispara rollback. O ponteiro ativo tem uma cópia de recuperação atualizada na
mesma transação; corrupção só do ponteiro pode ser reparada com pausa de aprendizado.
O ensaio de recuperação também confere uma amostra de evidência comprimida, seu
hash, fonte e commit na revisão preservada. Não é uma auditoria integral do acervo,
nem uma cópia externa independente do GitHub.


### Recuperar o gatilho de agenda

Workflow ativo e coleta manual bem-sucedida não comprovam disparo automático. Em ausência de eventos `schedule`, conferir fila e execuções, renovar os minutos do cron na branch padrão e acompanhar uma execução natural. A agenda permanece a cada quinze minutos; a coleta usa os minutos 13, 28, 43 e 58, e o monitor 06, 21, 36 e 51. O monitor também roda após cada coleta. A renovação não comprova a causa exata da interrupção nem garante pontualidade do GitHub. [Procedimento oficial](https://docs.github.com/en/actions/how-tos/troubleshoot-workflows#scheduled-workflow-stopped-running).

A operação é contínua por rodadas finitas. Mantém timeout de vinte minutos, concorrência serial e o orçamento de API existente; cota esgotada preserva o acervo. Não se transforma em loop sem limite, outro serviço ou aumento de custo. Se o próprio GitHub não criar os eventos de coleta e monitor, a supervisão interna também não executa: nenhuma execução manual pode ser apresentada como comprovação de regularidade automática.

Veja [avaliação, gateway e painel privado](agent-readiness.md) para os contratos de acesso, verificação de tarefas e limites de implantação.


### Cadência contínua com passagem de execução

O workflow `Research collection cadence` executa `collector/collection_clock.py` na main. Antes de aguardar a próxima tentativa, solicita um sucessor do próprio workflow. A concorrência do Actions mantém uma execução ativa e uma pendente; o sucessor assume quando a anterior termina. Cada execução do cadenciador tem limite de 80 minutos, com prazo interno de 75 minutos; cada coleta continua limitada a vinte minutos. Os períodos de espera são limitados e não executam código de fontes. O agendamento de quinze minutos dos dois workflows permanece como recuperação, sujeito às mesmas limitações do GitHub.

O cadenciador consulta as tentativas de coleta e aguarda completar 900 segundos desde a última criação. Uma coleta ativa ou na fila adia o disparo observado. Solicita somente `harvest.yml` e seu próprio workflow na main, com armazenamento obrigatório. Não repete POST de resultado incerto. A confirmação HTTP de dispatch significa solicitação aceita; o run ID, o sucessor na fila, a execução e a persistência precisam de leitura posterior. Não há garantia de intervalo exato nem recuperação fora de uma indisponibilidade geral do Actions.

`config/collection-clock.json` contém ativação, intervalo de 900 segundos e orçamento de 225 chamadas primárias por rodada. Quatro rodadas usam como meta até 900 chamadas por hora, deixando margem para monitoramento e coordenação dentro da cota já existente. A API pode impor espera ou menor orçamento efetivo; buscas têm sua própria cota. A coleta manual oferece 225, 500 ou 1000 chamadas. Não há aumento de cota, gasto ou concorrência de coleta para compensar esgotamento.

O job de cadência recebe `contents: read` e `actions: write` apenas no GITHUB_TOKEN efêmero do repositório público. O script restringe os destinos e a branch. Não recebe VAULT_TOKEN, TRIAL_READ_TOKEN, credenciais de consumidores ou permissão de escrita de conteúdo. Coletor e monitor mantêm seus escopos anteriores. Usa somente runner Ubuntu padrão já permitido para este repositório público; não contrata runner ou serviço, não cria PAT e não produz artifacts.

O monitor distingue ausência do cron nativo e cadenciador ativo. Uma execução ativa de cadência, recente e acompanhada de tentativa de coleta nos últimos trinta minutos, transforma a falta de cron em aviso explícito. Um cadenciador ativo sem tentativa recente gera alerta; um sucesso manual isolado não basta para ocultar agenda interrompida.

Para parar a cadeia, definir `enabled: false` e integrar: o próximo sucessor lê essa configuração e termina sem enfileirar outro. Uma execução que já leu a versão anterior pode completar uma última tentativa. Para parar imediatamente, desabilitar o workflow e cancelar somente suas execuções ativa/pendente. O cron de `harvest.yml` é independente; desabilitá-lo também se a intenção for pausar toda coleta. Preservar dados, releases, histórico e as permissões restantes.

Referências oficiais: [dispatch com GITHUB_TOKEN](https://docs.github.com/en/actions/concepts/security/github_token), [uso de runners padrão em repositórios públicos](https://docs.github.com/en/actions/concepts/billing-and-usage). A disponibilidade e os limites continuam sendo os do GitHub.

### Reconciliação de atualização do acervo

Uma rejeição HTTP 422 ao avançar a referência Git exige nova leitura: se o commit exato já estiver aplicado, a gravação é confirmada sem repetir a mutação. Se a referência mudou, há no máximo uma reconstrução sobre a nova revisão, somente após comparar árvores completas e comprovar que nenhum arquivo de destino foi alterado. Conflito no mesmo arquivo, árvore truncada, revisão explicitamente fixada ou nova rejeição interrompem a gravação. A atualização continua sem force; falhas não são registradas como sucesso.

As rodadas despachadas pelo bot do cadenciador também executam o monitor no próprio job, com `always()`, após a coleta e a limpeza temporária. Isso cobre a ausência observada de um evento `workflow_run` posterior. O passo tem timeout de cinco minutos, conserva o resultado de falha anterior e recebe somente permissões de leitura do Actions/conteúdo/checks; os tokens privados já configurados mantêm seus escopos. O cron e os gatilhos anteriores do monitor permanecem como cobertura adicional.

Na checagem interna, somente um heartbeat salvo com o ID da própria execução e confirmado como a tentativa mais recente ainda em andamento substitui o alerta de uma falha anterior. Outro monitor, outra execução ou heartbeat de falha não recebem essa exceção. A falha original de qualquer passo continua determinando o resultado do job.
