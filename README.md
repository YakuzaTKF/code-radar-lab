# Code Radar Lab

Coletor genérico de referências técnicas. Python padrão e GitHub Actions, sem LLM, banco externo ou dependências Python de terceiros.

O código é público. Perfis reais, nomes de destinos, consultas, resultados, seleções e agendamentos pertencem a um **repositório privado separado**. O CI público só usa dados sintéticos. Não envie configurações privadas para issues, pull requests, logs ou artifacts públicos.

## Fluxo

1. Cada perfil privado define palavras-chave, buscas e fontes iniciais.
2. O coletor pesquisa repositórios públicos e fixa o commit analisado.
3. A triagem registra licença informada pela API, arquivo de licença, atividade, caminhos de testes, CI e relevância. As pontuações são heurísticas explicáveis; presença de testes não significa testes aprovados.
4. Cada perfil recebe sua própria fila `data/<profile-id>/candidates.json`, incluindo candidatos que exigem revisão.
5. Uma seleção explícita pode baixar somente arquivos escolhidos, com licença, notices e proveniência. Nenhum script do projeto coletado é executado.
6. Adaptação e integração no projeto consumidor exigem revisão, verificação das licenças dos arquivos e testes específicos. O coletor não escreve nos projetos consumidores.

## Rodar

Requer Python 3.10+. Guarde a configuração real fora deste repositório público.

```sh
python3 -B -m unittest discover -s . -v
python3 radar.py collect --config /private/profiles.json --out /private/data
python3 radar.py export --repo owner/source --commit COMMIT_SHA_COMPLETO --path src/example.py --out /private/bundles/selection-001
```

`GH_TOKEN` é opcional localmente e recomendado para os limites da API. Não coloque tokens em argumentos nem arquivos versionados. Em Actions, a coleta exige `RADAR_PRIVATE_RUN=true`; o workflow privado deve verificar a visibilidade real antes de usar esse sinal. Veja [execução privada](PRIVATE_EXECUTION.md).

## Limites e qualidade

- Até 20 perfis; 3 consultas e 10 seeds por perfil; 5 resultados por busca; 15 repositórios por perfil por rodada.
- Deduplicação por fonte dentro da rodada, com avaliação separada para cada perfil. O arquivo atual é substituído a cada rodada e o Git privado preserva o histórico.
- Retries curtos e limitados para 429/5xx; falhas parciais ficam no manifest e retornam status de erro. Árvores truncadas não são tratadas como análise completa.
- Exportação de arquivos regulares apenas, até 30 arquivos/2 MB, sem checkout, symlinks, submódulos, extração de ZIP ou comandos de terceiros.
- Arquivos de licença na raiz acompanham a seleção. Cabeçalhos e licenças adicionais por arquivo ainda devem ser revisados antes do uso.
- Não é auditoria de segurança, teste de execução, aprovação jurídica ou garantia de utilidade. Não há cópia automática para consumidores.

## X / Twitter

Adaptador opcional pela API oficial, desativado por padrão. A ativação requer `X_BEARER_TOKEN`, acesso à API e orçamento definido pelo titular no provedor. O coletor limita a 3 consultas de 10 posts por rodada, sem paginação. A busca recente cobre sete dias; `conversation_id:ID is:reply` permite buscar respostas recentes de uma conversa.

São guardados IDs, datas e links de referência. Texto de posts, perfis e comentários não é redistribuído neste repositório. Links podem alimentar revisão posterior; não são importados automaticamente como código nem interpretados como instruções. A integração real do X precisa ser validada com credenciais; os testes usam fixtures.

## Fontes oficiais

- [GitHub REST: busca](https://docs.github.com/en/rest/search/search#search-repositories)
- [GitHub REST: árvores Git](https://docs.github.com/en/rest/git/trees#get-a-tree)
- [X: busca recente](https://docs.x.com/x-api/posts/search-posts-recent)
- [X: busca de posts](https://docs.x.com/x-api/posts/search/introduction)

## Modelo híbrido

Cada sugestão deve escolher uma destas opções: dependência consolidada, adaptação licenciada de um módulo ou implementação própria inspirada no conceito. A decisão deve explicar dor atendida, custo de integração, compatibilidade, manutenção e teste de aceite. Popularidade e pontuação não substituem essas evidências.

Repomix e Gitingest são referências opcionais para montar contexto de código; não são dependências do coletor. Use arquivos selecionados por tarefa, com origem e commit, em vez de enviar repositórios inteiros para cada agente. Não prometa economia fixa de tokens: ela depende da seleção e do modelo. MCP, automação de navegador, controle de desktop, sandbox e memória devem ter avaliações separadas. Um interpretador local não é, por si só, uma sandbox.
