# Pesquisa de toda a operação — versão 2

A descoberta passa a cobrir operação e produto em conjunto, sem publicar identidades,
problemas ou configuração dos consumidores. O catálogo público tem 14 assuntos
genéricos e o motor identifica 12 famílias de mecanismos. A configuração privada
define as frentes, necessidades e critérios de aceite dos produtos.

## Fluxo implementado

1. Rotacionar a ordem dos assuntos públicos por hora; esgotar busca adia trabalho,
   não permite enviar perguntas privadas a uma API pública.
2. Preservar a prioridade de fontes inéditas e as faixas de idade; dentro de cada
   faixa, intercalar perfis e assuntos. A reserva de exploração continua vigente.
3. Direcionar a seleção de código pelos caminhos dos pilares e mecanismos observados.
   A seleção alterna entre frentes em vez de esgotar os caminhos da primeira.
4. Para fontes com caminhos relevantes, ler no máximo oito arquivos de implementação
   ou teste, além de até três avisos da raiz, em até 48 mil caracteres. A leitura
   permanece vinculada ao commit. O limite por trecho continua em oito mil caracteres.
   Trechos podem começar perto de um identificador relevante; a linha inicial é registrada.
5. Triar até 24 cartões por perfil, distribuídos pelos pilares dentro das mesmas
   faixas de qualidade. O limite semântico global de 200 cartões continua vigente.
6. Gravar cobertura por pilar e uma fila de comparação com a identidade atualizada
   do consumidor, quando disponível. Nenhuma identidade de versão comprova comportamento.

SQL, Terraform e YAML são elegíveis como referências textuais para investigar dados,
infraestrutura e pipelines. Conteúdo baixado nunca é executado. Os mesmos filtros de
caminho, tipo, tamanho, padrões de credenciais e licença continuam aplicáveis.

## Saídas privadas

| Arquivo | Significado |
| --- | --- |
| `data/research-coverage.json` | Cobertura da rodada por pilar: fonte encaminhada, ideia triada ou lacuna |
| `data/research-comparison-queue.json` | Comparações preparadas; execução, benefício e adoção permanecem falsos |
| `data/research-consumer-baselines.json` | Repositório, commit e data observados por acesso autorizado |
| `data/research-plan.json` | Escopo e etapas do programa de pesquisa |
| `data/research-workspaces.json` | Índice de navegação por produto; não contém resultados misturados |
| `data/profiles/<perfil>/research-index.json` | Índice das frentes de um único produto |
| `data/profiles/<perfil>/pillars/<frente>.json` | Fontes, ideias, quarentena e comparações daquela frente |

Cada frente recebe um arquivo próprio, incluindo frentes sem resultados. Uma fonte
pode ser citada por várias frentes, mas os caminhos sugeridos e as propostas são
recortados para a frente do arquivo. Evidências brutas ficam no arquivo histórico
da fonte e commit e são referenciadas, sem replicar textos entre produtos.
As saídas gerais anteriores continuam para compatibilidade e auditoria; a entrada
recomendada para trabalho é o índice do produto e, depois, o arquivo de sua frente.

A triagem semântica agora mede a relação com cada pilar separadamente. Uma pontuação
alta para uma necessidade não libera a mesma proposta para outra necessidade com
baixa similaridade. Rejeições por pilar são registradas, sem reduzir os limiares.

A identidade do consumidor expira para fins de comparação após sete dias. O runner
público não recebe credencial dos consumidores e não atualiza essa identidade por
conta própria. A releitura exige o acesso autorizado já existente; não há ampliação
automática de permissões. O estado `consumer_review_required` significa que ainda
falta inspecionar a implementação real, procurar uma alternativa menor e medir o baseline.

## Etapas e provas necessárias

| Etapa | Prova para concluir |
| --- | --- |
| Cobertura e coleta direcionada | Testes de justiça da fila, limites, proveniência, privacidade e uma rodada real |
| Comparação com o consumidor | Inspeção atual da implementação e registro do que já existe ou falta |
| Experimento | Fonte/licença revisadas, baseline e candidato equivalentes, isolamento e métricas reproduzíveis |
| Calibração semântica | Amostra rotulada por frente, casos reservados e medição de falsos positivos/negativos |
| Adoção no produto | Compatibilidade, benefício demonstrado, recuperação e gates do consumidor |

A implantação desta versão inicia o programa completo e prepara suas filas. Não
executa benchmarks de fontes de terceiros, não certifica os produtos e não converte
uma hipótese em mudança automática de produção. Os avaliadores sintéticos existentes
continuam medindo somente seus contratos e não comprovam benefício de código minerado.

## Continuidade e limites

A agenda de coleta continua nos minutos 13, 28, 43 e 58. O monitor também é acionado
após a conclusão de uma coleta na branch padrão, além da sua agenda independente.
Ele usa checkout da branch padrão e não executa artifacts ou código da rodada.
Isso melhora o acompanhamento de uma execução observada; não garante que o GitHub
vá entregar todos os eventos de agenda. Não há novo serviço, credencial ou monitor externo.

As cotas da API, limites de memória, arquivos, armazenamento e recusas não são elevados
para fabricar volume. Um contexto maior pode reduzir a quantidade de fontes lidas na
mesma cota; avalie cobertura e utilidade, não apenas bytes. Os limiares semânticos e
os bloqueios de CI, licença e integridade permanecem separados e não foram relaxados.

## Medição e continuidade — versão 3

O coletor grava `data/research-measurements.json` com rendimento por cem requisições
core, reutilização, cobertura com fontes e com ideias triadas, concentração por fonte
e motivos de quarentena. Taxa de aceitação não é precisão. Precisão, recall e benefício
permanecem sem valor até existir uma avaliação independente apropriada.

Cada produto recebe `research-next-actions.json` com tarefas por frente e uma amostra
de revisão que reserva decisões aceitas e recusadas. A cobertura anterior alimenta
a prioridade dos contextos: dentro das políticas de qualidade e urgência existentes,
frentes sem ideia triada recebem prioridade. Uma lacuna não vira aprovação automática.

A triagem exige que o mesmo fragmento sustente a necessidade e o mecanismo. Também
exige ao menos dois termos do mecanismo no texto de uma implementação, sem usar só
nomes de caminhos. Essa é uma verificação lexical adicional, não compreensão factual.
Formulários de issues e fixtures de avaliação não valem como implementação. YAML é
evidência apenas de pipeline de entrega em `.github/workflows/`. Limiares não mudam.

Respostas malformadas de uma fonte são isoladas e registradas sem apagar a evidência
anterior. Leituras com falha de rede têm até três tentativas, todas debitadas da cota.
Não há repetição indiscriminada de gravações. Falhas registram tipo, fase e linhas
de módulos próprios; mensagens, variáveis, credenciais e caminhos privados não são
publicados. O heartbeat e `data/failures/<run>.json` preservam esse diagnóstico quando
o armazenamento está disponível. Um log histórico sem esses detalhes não permite
reconstruir retroativamente uma causa específica com certeza.

## Ciclo contínuo de evolução

O monitor atualiza `data/research-evolution.json` uma vez por coleta gravada e saudável,
com até 32 observações. Invocações repetidas do monitor não contam como novas coletas.
Cada produto recebe seu próprio `research-evolution.json`, com lacunas por frente.
Três rodadas consecutivas sem ideia triada pedem revisão da estratégia de evidência.
O coletor consome esse estado para aumentar, de forma limitada, a prioridade dos
contextos dessas frentes; urgência, qualidade, justiça e cota continuam precedendo
esse ajuste. Uma rodada com ideia triada zera a sequência daquela frente apenas.

O ciclo registra mudança de cobertura sem tratá-la como ganho causal. Não reescreve
código nem reduz limiares, não executa referências e não promove ideias a produção.
O estado é lido em uma revisão privada fixa e salvo com controle de concorrência.
