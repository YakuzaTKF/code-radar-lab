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

A agenda de coleta continua nos minutos 02, 17, 32 e 47. O monitor também é acionado
após a conclusão de uma coleta na branch padrão, além da sua agenda independente.
Ele usa checkout da branch padrão e não executa artifacts ou código da rodada.
Isso melhora o acompanhamento de uma execução observada; não garante que o GitHub
vá entregar todos os eventos de agenda. Não há novo serviço, credencial ou monitor externo.

As cotas da API, limites de memória, arquivos, armazenamento e recusas não são elevados
para fabricar volume. Um contexto maior pode reduzir a quantidade de fontes lidas na
mesma cota; avalie cobertura e utilidade, não apenas bytes. Os limiares semânticos e
os bloqueios de CI, licença e integridade permanecem separados e não foram relaxados.
