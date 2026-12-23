# Code Radar Lab

Minerador de referências técnicas com **Python padrão e GitHub Actions**. Busca projetos públicos, verifica sinais de qualidade e monta contexto compacto de arquivos úteis. Código público; destinos, perfis reais, resultados e histórico de pesquisa ficam em um armazém privado separado.

## O que já faz

- Descobre por cinco assuntos genéricos: mineração/contexto, agentes/memória, navegador/desktop, mídia e qualidade web. `catalog.json` inclui as referências iniciais e buscas com limites mínimos de popularidade; stars apenas reduzem ruído.
- Pesquisa além das fontes iniciais. Até 500 fontes por rodada, três consultas de análise simultâneas, orçamento de até 1.000 tentativas HTTP à API e até 96 pacotes de contexto. Cada chamada pode fazer até três tentativas curtas para erros transitórios.
- Identifica cada análise pelo commit. Com estado privado configurado, reaproveita a árvore e o contexto de fontes sem mudança; atualiza metadados e check-runs. Resultados descobertos além do orçamento ficam adiados, sem afirmar cobertura total.
- Separa licença, arquivo de licença, relevância, atividade, caminhos de testes e resultados declarados de CI. Falha de CI observada exige revisão. O coletor não executa testes dos projetos minerados.
- Seleciona até quatro arquivos de código e tenta incluir um teste. Exclui symlinks, builds, assets e binários; registra limites, arquivos ignorados e padrões de credenciais. Esse filtro não equivale a uma varredura completa de segredos.
- Gera contexto JSON por fonte, com caminhos, símbolos, trechos, origem, commit e hashes. Até 30 mil caracteres por fonte e oito mil por arquivo; estimativa de tokens por caracteres, explicitamente aproximada. Não remove comentários nem usa Tree-sitter.
- Reclassifica as fontes para cada perfil privado e salva filas separadas por consumidor, em um único commit no armazém. Fontes que falharam preservam seu estado anterior, mas não aparecem como análise fresca. Descobertas de páginas anteriores continuam na fila de atualização, em vez de sumirem na busca seguinte.

Veja [RESEARCH.md](RESEARCH.md) para os arquivos de Repomix, Gitingest, PyDriller, Perceval e Scorecard que orientaram as decisões. O código do coletor é próprio; essas ferramentas não são instaladas no runner.

## Execução pública, resultados privados

O workflow `Discover and package public sources` roda no runner padrão Ubuntu do repositório público, a cada 15 minutos e por execução manual. Ele publica **apenas contagens agregadas** no resumo. Não cria artifacts, issues, releases ou commits públicos com dados coletados. Arquivos temporários são removidos ao final.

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
python3 -B harvest.py --catalog catalog.json --out /private/survey --max-repos 500 --pack-limit 96 --api-budget 1000 --search-size 100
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

A rotina verifica a cota nos minutos 02, 17, 32 e 47 de cada hora. Sem cota suficiente, sai sem substituir os dados salvos. O limite efetivo é a cota primária disponível do token do GitHub, consultada ao iniciar, com até mil tentativas HTTP nessa cota por rodada, incluindo retries. As buscas sempre incluem a primeira página e, quando há resultados suficientes, acrescentam uma página rotativa válida. Usam o limite separado informado pelo GitHub, com espaçamento entre chamadas; o total de chamadas pode incluir também buscas e a consulta gratuita de cota. Não há uma franquia diária fixa configurada: as cotas são por hora. A coleta usa até 100 resultados por consulta e alterna páginas por hora. Referências revisitadas há menos de uma hora não tomam a frente de fontes ainda não analisadas. Fontes novas e antigas entram numa fila preservada; lotes de 15 análises alternam com até quatro novos contextos, evitando gastar toda a cota só em metadados. O motor continua enquanto houver trabalho elegível e cota. Guardas de 500 fontes e 96 seleções de contexto limitam memória e execução; não são promessas de volume. O GitHub pode atrasar ou omitir agendamentos.

Quando a cota acaba, o trabalho restante é adiado explicitamente, sem tentar furar o limite nem transformar o adiamento em erro de fonte. Pacotes interrompidos por cota não são apresentados como completos. As três sugestões para o proprietário permanecem separadas do volume coletado. Não há expansão de credenciais, serviços pagos ou execução de código minerado.

Árvores grandes ou truncadas recebem leitura por subárvores, limitada a 24 chamadas extras e 16 mil entradas por fonte. Essa amostra é marcada como parcial e exige revisão; não vira aprovação automática. Repositórios confirmados como vazios por metadados e erro 409 ficam sete dias em espera. Outros conflitos continuam sendo erros.

As evidências comprimidas ficam por fonte e commit em `data/sources/`. O catálogo privado usa formato 3 e `context_pack_references` para apontar a essas evidências, evitando duplicar os textos. O cache de trabalho preserva até 1,4 MB de árvores/contextos e uma fila limitada de referências recentes; a limpeza do cache não apaga os arquivos históricos. `data/runs/<dia>/<execução>-<tentativa>.json` guarda a fila descoberta, as fontes analisadas, referências aos arquivos, sugestões e limitações de cada rodada. `data/collection-metrics.json` soma os últimos 90 dias de observações. Saídas maiores usam lotes de armazenamento dentro dos limites, e o estado da rodada é atualizado por último.
