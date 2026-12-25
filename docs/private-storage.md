# Armazém privado

O motor da coleta diária roda no repositório público. O armazém privado recebe JSON pela API do GitHub e não precisa executar Actions. Isso mantém código reutilizável público e configuração/resultados reservados.

No armazém, mantenha `profiles.json`, com 1 a 20 perfis. Cada perfil usa um `id` genérico, palavras-chave, fontes explícitas opcionais e a referência do consumidor, se desejado. Não envie esses valores para o catálogo público.

A coleta pública é ampla e genérica. As consultas privadas dos perfis não são executadas no workflow público; o roteamento privado aplica palavras-chave e fontes ao conjunto descoberto. Para ampliar a descoberta sem expor interesses de um consumidor específico, adicione assuntos genéricos ao catálogo público.

Saídas:

- `data/catalog.json`: análise por assunto, falhas, avisos e contextos por fonte.
- `data/harvest-state.json`: snapshots e contextos para reaproveitamento na próxima rodada.
- `data/profiles/<id>/candidates.json`: fila separada do consumidor correspondente.

Decisões e adaptações continuam em `decisions/` e `bundles/`; o coletor não altera esses diretórios nem os repositórios consumidores. Um contexto não é uma aprovação de integração.

O armazenamento usa tokens temporários de instalação de um GitHub App dedicado. Cada job emite seu token; a action oficial o revoga ao terminar. Não há fallback para PAT ou dependência de renovação mensal. A chave privada do App fica em um secret protegido e não tem vencimento por data; revogação, perda de acesso ou comprometimento continuam exigindo intervenção. A consulta de fontes públicas usa o token padrão do workflow, separado. O cliente de armazenamento rejeita destino público e caminhos fora de `data/*.json`, preserva outros arquivos e rejeita atualização concorrente em vez de forçar o histórico.

## Configuração e ativação

O proprietário cria e instala um App somente no armazém privado, com Metadata: read e Contents: read/write. O App não precisa de webhook, acesso a contas, Actions ou outros repositórios. O destino permanece exclusivamente no secret existente `VAULT_REPOSITORY`; nomes, IDs e conteúdo privado não devem ser adicionados ao código público.

No coletor, configure a variável `VAULT_APP_CLIENT_ID` e o secret `VAULT_APP_PRIVATE_KEY` pela interface protegida do GitHub. A criação/instalação do App e a entrada da chave exigem confirmação nativa do titular. Não copiar a chave para chat, Git, arquivo de diagnóstico ou logs. Federação OIDC sem chave exige App privado pertencente à organização do workflow; este caminho não transfere repositórios nem amplia instalações para contornar essa condição.

`storage_identity.py` deriva o destino do secret, mascara seu nome antes de passá-lo à action e recusa outro proprietário ou o próprio coletor como armazém. Antes de ler/gravar, confirma pelo endpoint de instalação que o token alcança exatamente um repositório, privado e igual ao destino configurado, e lê sua revisão. Isso recusa PATs, tokens com escopo amplo e destino público. O token tem somente Contents: write nos jobs que publicam; manutenção `status`/`drill` e o preflight pedem somente leitura.

Primeiro execute **Verify private storage App identity**, na `main`: valida autenticação e escopo sem alterar dados. Depois confira uma execução legítima de monitor/coleta com persistência, revisão e revogação do token, antes de retirar o PAT antigo. Não integrar a troca dos consumidores antes de a configuração protegida estar pronta. A preparação e testes offline não comprovam a instalação ou a execução real.

Em falha de troca, preserve o último estado salvo e diagnostique permissões/configuração; a rotina falha explicitamente. Não registrar sucesso, usar PAT silenciosamente, aumentar escopo ou gerar tráfego para esconder a falha. O watchdog continua registrando atraso. A retirada posterior de credenciais antigas exige comprovar a ausência de consumidores. Os workflows públicos não injetam `TRIAL_READ_TOKEN`, que não está configurado neste coletor. A verificação pública de evidências usa o token efêmero do próprio job; a leitura de evidências em consumidores privados continua sem cobertura, e não justifica ampliar o App do armazém.

Os logs públicos mostram contagens e o resultado da persistência. Nenhum artifact é enviado. Não adicione passos de debug que imprimam variáveis, dados do armazém, respostas HTTP ou tokens. O branch padrão contém código com acesso à credencial: revise mudanças antes de executá-las.
## Limite do grafo de trabalho

O grafo ativo respeita os tetos de 3.000.000 bytes UTF-8, 8.000 nós e 30.000 relações. A seleção inclui hipóteses com o fecho completo de suas relações de saída, prioriza o contexto atual e distribui hipóteses novas em rodadas por perfil antes do histórico recente. Um conjunto que não cabe é omitido por inteiro; `retention.omitted_nodes` e `retention.omitted_edges` registram essa seleção, e a cobertura conta somente hipóteses presentes no grafo ativo.

Essa seleção limita o índice de trabalho. Snapshots imutáveis e evidências arquivadas continuam preservados e recuperáveis nas revisões de origem; nenhuma geração histórica é apagada por essa rotina. O limite de validação permanece obrigatório. Falhas de integridade usam código diagnóstico fixo, sem publicar mensagens de exceção ou dados privados.

## Disponibilidade das fontes públicas

Ausência (404) no endpoint de metadados de uma fonte gera espera de sete dias. Mudança de endereço (301/308) ou bloqueio explícito do repositório por ToS/DMCA exige revisão da fonte e não é repetido automaticamente. A rotina não segue redirecionamentos nem tenta contornar bloqueios. Preserva o snapshot anterior, seu horário de observação e sua referência de arquivo; registra a verificação de disponibilidade separadamente em `harvest-state`.

Essas fontes ficam contabilizadas em `unavailable_sources`, com motivo e aviso privado, enquanto as fontes disponíveis continuam sendo processadas. Para liberar uma fonte movida/bloqueada, o responsável precisa revisar a referência e limpar o marcador `requires_source_review` e o prazo de espera no estado privado. Falhas de autenticação/cota, um 403 sem bloqueio explícito, falhas de conteúdo/commit e erros de formato continuam sendo falhas da coleta. `complete` indica a ausência dessas falhas na rodada; não significa cobertura integral de todas as fontes descobertas nem aprovação de adoção.
