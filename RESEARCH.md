# Referências estudadas e decisões de implementação

O coletor continua em Python padrão. Nenhum destes projetos é instalado ou executado pelo workflow. As implementações deste laboratório foram escritas para seu escopo limitado; os projetos abaixo serviram de referência arquitetural e continuam identificados por commit.

| Fonte primária inspecionada | Licença informada | Mecanismo estudado | Aplicação neste coletor |
| --- | --- | --- | --- |
| [Repomix — coleta](https://github.com/yamadashy/repomix/blob/f1ce6d620a39a2ebb32da9f0e325afeb96e05e2f/src/core/file/fileCollect.ts) e [seleção](https://github.com/yamadashy/repomix/blob/f1ce6d620a39a2ebb32da9f0e325afeb96e05e2f/src/core/file/fileSearch.ts) | MIT | Seleção e limites por arquivo; configuração de exclusões | `context_pack.py`: seleção de fontes regulares, exclusão de builds/assets e limites de contexto |
| [Gitingest — ingestão](https://github.com/coderamp-labs/gitingest/blob/4e259a02fe72115bee538271622f1234a81c8e1a/src/gitingest/ingestion.py) e [arquivos](https://github.com/coderamp-labs/gitingest/blob/4e259a02fe72115bee538271622f1234a81c8e1a/src/gitingest/utils/file_utils.py) | MIT | Metadados, limites de tamanho e leitura de conteúdo | Contexto JSON com símbolos, trecho, origem, SHA do commit e indicação de truncamento |
| [PyDriller — Repository](https://github.com/ishepard/pydriller/blob/9729e010b0a07378e20382dabeda5d5dfb5d40de/pydriller/repository.py) | Apache-2.0 | Seleção de histórico e análise por commit | `harvest.py`: identifica commit novo e reaproveita árvore já observada quando o SHA não mudou |
| [Perceval — GitHub](https://github.com/chaoss/grimoirelab-perceval/blob/38bc394b14394c5083e4927fdf84da509440d7ce/perceval/backends/core/github.py) | GPL-3.0 | Coleta incremental e tratamento de limites por backend | Estado por fonte, orçamento por rodada, erros parciais e priorização de fontes ainda não observadas; código próprio, sem incorporar o backend GPL |
| [OpenSSF Scorecard — checks](https://github.com/ossf/scorecard/blob/c138c5e688a98b67da39a3bbd54c3289513d4f95/docs/checks.md) | Apache-2.0 | Evidências e verificações separadas | Sinais explícitos de licença/testes/CI; consulta de check-runs no commit analisado; falha observada encaminha para revisão |

O coletor **não executa o Scorecard**, não reproduz sua pontuação e não atesta a segurança dos projetos. Check-runs são declarações dos próprios projetos; uma conclusão de sucesso não prova quais testes foram executados. Quando a API não está disponível, isso fica registrado como ausência de evidência.

## Outras referências iniciais do catálogo

- [Facade Code](https://github.com/y5ez3g/facadecode): coordenação de agentes e terminais.
- [Playwright MCP](https://github.com/microsoft/playwright-mcp): interface MCP para automação de navegador.
- [Windows-MCP](https://github.com/CursorTouch/Windows-MCP): interação com aplicativos Windows.
- [E2B](https://github.com/e2b-dev/E2B): ambientes de execução.
- [Open Interpreter](https://github.com/openinterpreter/openinterpreter): execução e ferramentas.
- [Mem0](https://github.com/mem0ai/mem0): memória persistente.

Essas entradas são fontes de pesquisa, sem instalação nem adoção automática. Compatibilidade de runtime, licença por arquivo, custo, telemetria e teste de aceite devem ser avaliados antes de integrar em um consumidor.
