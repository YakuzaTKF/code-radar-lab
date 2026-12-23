# Code Radar Lab

Minerador de referências técnicas com **Python padrão e GitHub Actions**. Busca projetos públicos, verifica sinais de qualidade e monta contexto compacto de arquivos úteis. Código público; destinos, perfis reais, resultados e histórico de pesquisa ficam em um armazém privado separado.

## O que já faz

- Descobre por cinco assuntos genéricos: mineração/contexto, agentes/memória, navegador/desktop, mídia e qualidade web. `catalog.json` inclui as referências iniciais e buscas com limites mínimos de popularidade; stars apenas reduzem ruído.
- Pesquisa além das fontes iniciais. Até 120 fontes por rodada, três consultas de análise simultâneas, orçamento de até 800 tentativas HTTP à API e até 24 pacotes de contexto. Cada chamada pode fazer até três tentativas curtas para erros transitórios.
- Identifica cada análise pelo commit. Com estado privado configurado, reaproveita a árvore e o contexto de fontes sem mudança; atualiza metadados e check-runs. Resultados descobertos além do orçamento ficam adiados, sem afirmar cobertura total.
- Separa licença, arquivo de licença, relevância, atividade, caminhos de testes e resultados declarados de CI. Falha de CI observada exige revisão. O coletor não executa testes dos projetos minerados.
- Seleciona até quatro arquivos de código e tenta incluir um teste. Exclui symlinks, builds, assets e binários; registra limites, arquivos ignorados e padrões de credenciais. Esse filtro não equivale a uma varredura completa de segredos.
- Gera contexto JSON por fonte, com caminhos, símbolos, trechos, origem, commit e hashes. Até 30 mil caracteres por fonte e oito mil por arquivo; estimativa de tokens por caracteres, explicitamente aproximada. Não remove comentários nem usa Tree-sitter.
- Reclassifica as fontes para cada perfil privado e salva filas separadas por consumidor, em um único commit no armazém. Fontes que falharam preservam seu estado anterior, mas não aparecem como análise fresca. Descobertas de páginas anteriores continuam na fila de atualização, em vez de sumirem na busca seguinte.

Veja [RESEARCH.md](RESEARCH.md) para os arquivos de Repomix, Gitingest, PyDriller, Perceval e Scorecard que orientaram as decisões. O código do coletor é próprio; essas ferramentas não são instaladas no runner.

## Execução pública, resultados privados

O workflow `Discover and package public sources` roda no runner padrão Ubuntu do repositório público, a cada hora e por execução manual. Ele publica **apenas contagens agregadas** no resumo. Não cria artifacts, issues, releases ou commits públicos com dados coletados. Arquivos temporários são removidos ao final.

Para persistência, configure estes **Actions secrets** no coletor:

| Secret | Valor e escopo |
| --- | --- |
| `VAULT_REPOSITORY` | `owner/repository` do armazém privado; não coloque o destino no YAML público |
| `VAULT_TOKEN` | Token com Contents: read/write restrito somente ao armazém, ou token equivalente de GitHub App |

O `GITHUB_TOKEN` do runner consulta apenas fontes públicas. A credencial do armazém é usada pelo cliente de persistência; não é fornecida aos projetos minerados. O armazém deve ser privado e conter `profiles.json`, no formato de `example.json`. O campo opcional `target_repository` documenta o consumidor, sem conceder acesso ou escrever nele.

Sem os secrets, a execução manual pode fazer uma pesquisa de verificação: gera contagens e descarta resultados temporários. **Ela não salva no armazém nem faz análise incremental entre rodadas.** O agendamento diário exige persistência e termina com erro se ela não estiver configurada; nunca informa uma gravação que não ocorreu.

Os workflows que recebem a credencial executam apenas no branch padrão, por `schedule` ou `workflow_dispatch`; não executam em PRs. Alterações no código e nos workflows desse branch precisam de revisão por quem administra o coletor.

## Rodar e testar

Requer Python 3.10+; não há instalação de pacotes Python.

```sh
python3 -B -m unittest discover -s . -v
python3 -B harvest.py --catalog catalog.json --out /private/survey --max-repos 120 --pack-limit 24 --api-budget 800 --search-size 20
```

`GH_TOKEN` é recomendado para limites de API. Para exigir persistência use `--require-storage`. Não passe credenciais em argumentos nem arquivos versionados. `vault_store.py` salva apenas JSON sob `data/`; não altera configuração, código ou workflows no armazém. Conflitos de atualização são rejeitados sem forçar o histórico.

## Exportar uma seleção para revisão

```sh
python3 radar.py export --repo owner/source --commit COMMIT_SHA_COMPLETO --path src/example.py --out /private/bundles/selection-001
```

A exportação é explícita e inclui arquivos de licença/notices da raiz com proveniência. Contextos compactos contêm trechos e podem truncar uma licença longa: são referências para análise, não um bundle pronto para redistribuição. Verifique cabeçalhos, dependências e licenças por arquivo antes de incorporar qualquer trecho.

O comando legado `radar.py collect` continua disponível para configurações privadas; `harvest.py` é o motor do workflow público.

## Modelo híbrido

Cada proposta deve indicar uma opção: dependência consolidada, adaptação licenciada ou implementação própria inspirada no conceito. Registre dor atendida, origem, compatibilidade, custo de manutenção e teste de aceite. Pontuação, popularidade e presença de testes não provam utilidade nem segurança. A integração nos consumidores permanece uma mudança revisável.

## X / Twitter

Adaptador em `radar.py`, desativado por padrão e fora deste workflow público. Requer credencial, acesso e orçamento no provedor. Pesquisa recente de até sete dias, até três consultas de dez posts, guardando IDs e links. Consultas por `conversation_id` podem localizar respostas recentes. A integração real ainda precisa de validação com credenciais; os testes usam dados sintéticos.

## Documentação oficial

- [GitHub Actions: cobrança e uso](https://docs.github.com/en/actions/concepts/billing-and-usage)
- [GitHub Actions: escopo do GITHUB_TOKEN](https://docs.github.com/en/actions/concepts/security/github_token)
- [GitHub API: check-runs](https://docs.github.com/en/rest/checks/runs#list-check-runs-for-a-git-reference)
- [X: busca recente](https://docs.x.com/x-api/posts/search-posts-recent)


## Coleta contínua e histórico

A rotina está configurada para o minuto 17 de cada hora (até 24 rodadas diárias; o GitHub pode atrasar ou omitir agendamentos). Cada rodada pode analisar 120 fontes e selecionar 24 pacotes: tetos de 2.880 análises e 576 seleções por dia, não promessas de fontes únicas ou novos pacotes. As buscas públicas usam até 20 resultados por consulta e alternam entre cinco páginas; mecanismos exploratórios também mudam por hora. As três sugestões para o proprietário continuam separadas do volume coletado.

O coletor consulta a cota disponível antes de começar, reserva 50 chamadas e limita a rodada a 800 tentativas HTTP, incluindo retries. Buscas são espaçadas; cota de busca esgotada interrompe novas pesquisas. Não há expansão de credenciais, serviços pagos ou execução de código minerado.

Árvores grandes ou truncadas recebem leitura por subárvores, limitada a 24 chamadas extras e 16 mil entradas por fonte. Essa amostra é marcada como parcial e exige revisão; não vira aprovação automática. Repositórios confirmados como vazios por metadados e erro 409 ficam sete dias em espera, sem invalidar a coleta inteira. Outros conflitos continuam sendo erros.

Antes de atualizar o resumo privado, o motor grava evidências comprimidas por fonte e commit em `data/sources/`, em lotes de até 20 arquivos e quatro MB. O cache de trabalho é independente dos arquivos permanentes: conserva referências e até 1,4 MB de árvores/contextos, com até cinco mil referências arquivadas recentes. `data/runs/<dia>/<execução>-<tentativa>.json` preserva a lista de fontes, referências aos arquivos, sugestões e limitações de cada rodada. `data/collection-metrics.json` soma os últimos 90 dias de atividade; execuções manuais também entram nessas contagens. A cobertura diária é medida em observações, não em repositórios únicos.
