# Pesquisa para agentes: avaliação e acesso

O Radar pesquisa e entrega referências. Este pacote não executa agentes de programação,
não muda consumidores e não concede publicação em produção. A autonomia do executor
deve ser controlada separadamente por identidade, sandbox e regras do repositório.

## Piloto reproduzível

`collector/pilot.py` congela perguntas vinculadas a tarefas reais junto ao digest do
corpus e executa observações sem transformar ausência de rótulos em precisão zero.
Manifestos e resultados são arquivos privados. Os comandos criam arquivos novos e
recusam sobrescrever resultados existentes.

```sh
python3 collector/pilot.py freeze --index /private/index.json --input /private/questions.json --output /private/frozen.json
python3 collector/pilot.py run --index /private/index.json --input /private/frozen.json --output /private/observations.json
```

O arquivo de perguntas segue `library-task-questions.json`: `profile`, `questions`,
cada pergunta com `id`, `task_url` do próprio consumidor e `request` por pilar. Uma
variação da mesma tarefa não conta como uma tarefa independente. `split=reserved`
identifica uma reserva operacional, sem alegar avaliação cega ou independência de
perguntas já conhecidas. Separe tarefas/fontes relacionadas no planejamento do ensaio.

Rótulos opcionais são ligados a `manifest_digest`, `label_origin` (`agent_source_review`
ou `independent_review`) e `cases`: ID da pergunta, `expected_ids` e `rationale` de
10–1000 caracteres. A correspondência do revisor alegado não é verificada pelo formato.
Os commits esperados são obtidos do corpus congelado; mudar corpus/pergunta exige novo
manifesto. Rótulos do assistente são identificados como tal. O código não exige fila
humana nem converte uma declaração de revisão em prova independente.

```sh
python3 collector/pilot.py run --index /private/index.json --input /private/frozen.json --labels /private/labels.json --output /private/measured.json
python3 collector/pilot.py compare --input /private/baseline.json --other /private/candidate.json --output /private/comparison.json
```

A comparação exige o mesmo manifesto e corpus, informa deltas de recuperação/latência
e nunca autoriza promoção. A CLI usa busca lexical; a API Python `pilot.run(..., encoder)`
permite comparar o modelo local com os mesmos dados. Ensaios de programação com/sem
contexto continuam exigindo duas execuções reais da tarefa e os mesmos critérios.

## Conferência das execuções originais

O `trial` já suportado no feedback aceita `verification` opcional:

```json
{
  "execution_commit": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
  "run_attempt": 1,
  "checks_path": ".github/workflows/test.yml",
  "input_path": "tests/cases.json",
  "job_name": "verify",
  "step_name": "Run tests"
}
```

`input_digest` é SHA256 dos bytes do arquivo de entrada; `checks_digest`, dos bytes do
workflow, ambos na revisão efetivamente executada. `input_commit` continua identificando
a base comum da tarefa; `execution_commit` identifica o código de cada braço. O verificador
lê a execução, tentativa, job, etapa e arquivos do repositório correto. Recusa fork,
commit divergente, etapa ignorada, paginação incompleta e hashes incompatíveis. Não baixa
artefatos, executa testes remotos ou confia no tempo alegado: calcula a duração da etapa.

Para conferir execuções de consumidores privados, configure opcionalmente o secret
`TRIAL_READ_TOKEN` com acesso somente de leitura a Actions e conteúdo dos consumidores
autorizados. O `GITHUB_TOKEN` do coletor não concede acesso automático a outros repositórios
privados. Sem a credencial ou a permissão necessária, esses relatos ficam não verificados;
o código não emite credenciais nem amplia permissões.

O monitor consulta até seis relatos recentes por projeto, compartilhando teto de 24
requisições GitHub por rodada. Cota indisponível ou evidência antiga não vira sucesso.
Publica `library-verified-trials.json` e `operations-dashboard.json` por projeto no acervo.
Relatos sem vínculo continuam explicitamente não verificados. Mesmo uma etapa conferida
pode conter critérios insuficientes: isso comprova o registro da execução, não a qualidade
dos testes, a autoria do código, causalidade do ganho ou economia de tokens.

## Gateway de consulta

`collector/gateway.py` é uma interface HTTP de leitura com política imposta no servidor.
Cada token tem hash SHA256, expiração e lista explícita de projetos/pilares. Sem token
válido ou escopo permitido, o armazenamento não é consultado. O agente não escolhe arquivo,
revisão, comandos ou destino de rede. Não recebe `VAULT_TOKEN` nem acesso direto ao acervo.

O processo aceita até oito conexões simultâneas, timeout de cinco segundos, corpo JSON
de 8 KiB, até cinco referências e 12 mil caracteres por consulta. Cada credencial tem
limite de 1–60 pedidos/minuto (padrão 30), com teto compartilhado de 120 pedidos/minuto. O limite de contexto inclui a revisão adicionada
pelo gateway. Não há escrita de feedback, execução de código ou publicação nessa API.

O arquivo de política é privado, fora do repositório público:

```json
{
  "grants": [{
    "token_sha256": "SUBSTITUIR_PELO_SHA256_DO_TOKEN",
    "expires_at": "2027-01-01T00:00:00Z",
    "scopes": {"example-project": ["durability"]},
    "requests_per_minute": 30
  }]
}
```

Use um token aleatório forte gerado pelo operador, por exemplo com `secrets.token_urlsafe(32)`.
Entregue o token somente ao agente autorizado; guarde o hash na política. Remova a concessão
e reinicie o processo para revogar acesso. O servidor roda apenas em `127.0.0.1`, sem
credenciais padrão. Para acesso na nuvem, o operador deve fornecer um proxy TLS privado
no mesmo host, isolamento do processo, supervisão e proteção do arquivo de política.
Não exponha este servidor HTTP diretamente à internet ou a processos que possam ler seu
ambiente. O gateway não substitui isolamento do sistema operacional ou da nuvem.

```sh
python3 collector/gateway.py --policy /private/gateway-policy.json --port 8765
```

O servidor usa os secrets existentes `VAULT_REPOSITORY`/`VAULT_TOKEN`. Opcionalmente,
`SEMANTIC_MODEL_DIR` aponta para o modelo local verificado. Sem esse caminho, usa modo
lexical explícito; se um caminho fornecido falhar na verificação, o servidor não inicia.
Use `POST /v1/query` e `POST /v1/status`, `Content-Type: application/json` e
`Authorization: Bearer <token>`. O corpo contém perfil/pilar e, na consulta, pergunta.
Não coloque credenciais em URLs, logs ou argumentos de processo.

## Painel privado

Abra `/` no gateway. A página estática não contém dados; as consultas autenticadas
retornam conteúdo somente da frente permitida, além do estado agregado do serviço compartilhado (saúde, número de alertas e idade da gravação; sem dados de outros projetos). Mostra referências recentes, lacunas, divergências
de citação, tarefas sem contexto, execuções/pares conferidos, regressões e medições de
consumo/latência da própria credencial e frente desde o início do processo. Custo financeiro,
precisão sem rótulos e economia de tokens aparecem como não medidos. Os dados usam revisão
fixa do acervo e `no-store`; não há persistência do token no navegador ou telemetria externa.

O monitor produz resumos privados mesmo sem gateway em execução. O código do painel e do
gateway estar publicado não significa que um endpoint de nuvem foi provisionado, que
credenciais de agentes foram emitidas ou que agentes 24 horas foram ativados.

## Atualização por conteúdo

Árvores formato 3 retêm IDs dos blobs. Contextos formato 4 podem reaproveitar bytes entre
commits somente quando a árvore é completa, os blobs coletados e caminhos selecionados
não mudaram, e licença/manifests de dependências permanecem iguais. A proveniência é
atualizada para o commit observado e registra `reused_from_commit`. Falta de SHA, mudança
de seleção, licença, dependências ou implementação exige nova leitura. Isso não substitui
triagem semântica, atualização de CI ou análise de compatibilidade das APIs.

Hacker News mantém até 300 observações por até sete dias, prioriza IDs inéditos e rotaciona
a amostra. Reconfere cache após seis horas; não lê mais de 30 histórias por rodada nem
mais de 31 endpoints. Não renova datas apenas por reutilizar cache, preserva indisponibilidade
e continua sem token ou serviço pago adicional. O orçamento GitHub e a agenda permanecem iguais.
