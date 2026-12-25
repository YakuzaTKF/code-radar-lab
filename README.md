<h1 align="center">Code Radar Lab</h1>

<p align="center">
  <strong>Referências técnicas com evidência, contexto e triagem.</strong><br>
  Descoberta pública, análise semântica local e um acervo privado por projeto.
</p>

<p align="center">
  <a href="https://github.com/YakuzaTKF/code-radar-lab/actions/workflows/harvest.yml"><strong>Acompanhar coleta</strong></a>
  &nbsp; · &nbsp;
  <a href="https://github.com/YakuzaTKF/code-radar-lab/actions/workflows/monitor.yml">Saúde e recuperação</a>
  &nbsp; · &nbsp;
  <a href="docs/operations.md">Documentação</a>
  &nbsp; · &nbsp;
  <a href="docs/research-library.md">Biblioteca para agentes</a>
  &nbsp; · &nbsp;
  <a href="#executar-localmente">Começar</a>
</p>

<p align="center">
  <a href="https://github.com/YakuzaTKF/code-radar-lab/actions/workflows/ci.yml"><img src="https://github.com/YakuzaTKF/code-radar-lab/actions/workflows/ci.yml/badge.svg" alt="Testes do coletor"></a>
  <a href="https://github.com/YakuzaTKF/code-radar-lab/actions/workflows/harvest.yml"><img src="https://github.com/YakuzaTKF/code-radar-lab/actions/workflows/harvest.yml/badge.svg" alt="Última execução da coleta"></a>
  <a href="https://github.com/YakuzaTKF/code-radar-lab/actions/workflows/monitor.yml"><img src="https://github.com/YakuzaTKF/code-radar-lab/actions/workflows/monitor.yml/badge.svg" alt="Última execução do monitor"></a>
</p>

## Onde estão as atualizações?

Este repositório guarda o **código do coletor**. Cada coleta grava resultados no armazém privado configurado; ela não cria um commit público aqui. Uma página de código sem commits novos não significa que a coleta parou.

| O que conferir | Onde abrir |
| --- | --- |
| Execuções, horário, conclusão e contagens | [Actions → coleta](https://github.com/YakuzaTKF/code-radar-lab/actions/workflows/harvest.yml) → execução → resumo `collect` |
| Cadência contínua e sucessor enfileirado | [Actions → cadenciador](https://github.com/YakuzaTKF/code-radar-lab/actions/workflows/collection-clock.yml) |
| Integridade, atraso e ensaio de recuperação | [Actions → monitor](https://github.com/YakuzaTKF/code-radar-lab/actions/workflows/monitor.yml) |
| Última gravação e quantidade acumulada | `data/collection-metrics.json`, no armazém privado |
| Última tentativa, inclusive espera de cota | `data/collector-heartbeat.json`, no armazém privado |
| Perguntas reais sem contexto e motivo | `data/profiles/<perfil>/library-task-evaluation.json`, no armazém privado |
| Referências para consulta por frente | `data/profiles/<perfil>/library-health.json` e `library/<pilar>.json`, no armazém privado |
| Sugestões triadas e motivos da quarentena | `data/research-brief.json` e `data/semantic-review.json`, no armazém privado |

Os badges mostram a conclusão da última execução; **não comprovam que ela é recente**. Confira a data e o evento: `workflow_dispatch` é manual, `schedule` é automático. A agenda tenta coletar nos minutos 13, 28, 43 e 58 de cada hora; o GitHub pode atrasar ou omitir disparos. Aguardar cota preserva os dados anteriores.

O [cadenciador](docs/operations.md#cadência-contínua-com-passagem-de-execução) mantém uma execução finita e seu sucessor na fila, acionando a coleta quando completar quinze minutos desde a tentativa anterior. A continuidade passa a ter um gatilho além do cron, que permanece como recuperação. Coleta em andamento ou na fila impede outro disparo observado; a execução real continua serial. O intervalo é uma meta operacional sujeita a fila, API e disponibilidade do Actions.

### Verificação registrada

Em **23/12/2026**, a [coleta #14](https://github.com/YakuzaTKF/code-radar-lab/actions/runs/51373071913), disparada manualmente, concluiu às **11:54 UTC−4** e informou gravação privada e nova geração de conhecimento. Este é um registro histórico, não um painel atualizado automaticamente.

| Fontes analisadas | Novos contextos | Propostas triadas | Em quarentena | Erros de fonte |
| ---: | ---: | ---: | ---: | ---: |
| 195 | 46 | 9 | 53 | 0 |

Houve 5 avisos e 3 fontes adiadas pelo orçamento. O [monitor posterior](https://github.com/YakuzaTKF/code-radar-lab/actions/runs/51374773686) concluiu sem alertas, com ensaio de recuperação aprovado. Os [118 testes do commit publicado](https://github.com/YakuzaTKF/code-radar-lab/actions/runs/51372950081) passaram. Esses resultados não certificam precisão semântica em produção nem funcionamento ininterrupto do agendamento.

## O que faz

A [produção de evidências](docs/research-production.md) reserva orçamento para leitura de código, prioriza lacunas das tarefas reais, reinvestiga rejeições elegíveis e mede referências novas e perguntas atendidas. O cache comprimido preserva mais material dentro do mesmo teto. Os ganhos offline não substituem a medição nas coletas reais.

- Descobre fontes públicas por assuntos genéricos e reaproveita análises pelo commit exato.
- Usa o Hacker News como complemento público sem token: examina até 30 histórias Show HN por execução, com cache e amostragem rotativa e encaminha links de repositórios para investigação, sem tratar posts como evidência técnica.
- Reúne trechos de implementação, caminhos, origem e hashes sem executar código minerado.
- Separa sinais de licença, testes, CI, relevância e limitações de cobertura.
- Compara evidência de código com necessidades do projeto usando um modelo multilíngue local em CPU.
- Coloca evidência insuficiente, incompatível ou pouco relevante em quarentena; preserva o material bruto.
- Mantém snapshots verificáveis, ponteiro de recuperação e pausa de aprendizado após restauração.
- Distribui a pesquisa por perfis e assuntos, com leitura direcionada dos caminhos que sustentam cada frente. A [proposta de pesquisa da operação](docs/operation-research.md) descreve coleta, comparação, experimentos e provas ainda necessárias.
- Publica índices privados por pilar e uma [consulta RAG para agentes](docs/research-library.md), com busca lexical/semântica local, contexto limitado, citações e feedback ligado à versão da fonte.

Similaridade é uma triagem. Adotar uma ideia ainda exige revisão de fonte, licença, segurança e teste de benefício no consumidor. Se o modelo falhar, nenhuma sugestão bruta é liberada e a memória não é promovida.

## Organização

| Pasta | Conteúdo |
| --- | --- |
| [`collector/`](collector/) | Descoberta, contexto, triagem, persistência e recuperação |
| [`tests/`](tests/) | Testes offline e fixtures sintéticas |
| [`config/`](config/) | Catálogo público e exemplo genérico de perfis |
| [`requirements/`](requirements/) | Dependências fixadas da inferência semântica |
| [`docs/`](docs/) | Operação, armazenamento, exploração e referências |
| [`.github/workflows/`](.github/workflows/) | CI, coleta, monitor e manutenção de checkpoints |

Perfis reais, evidências, filas e histórico permanecem no armazém privado. Os caminhos `data/` desse armazém são contratos do coletor e não devem ser movidos manualmente.

## Executar localmente

Python 3.10 ou superior. Os testes offline usam a biblioteca padrão:

```sh
PYTHONPATH=collector python3 -B -m unittest discover -s tests -v
python3 -B collector/harvest.py --catalog config/catalog.json --out .radar-output --max-repos 500 --pack-limit 96 --api-budget 1000 --search-size 100
```

Sem armazenamento configurado, a execução local gera uma pesquisa temporária. Para persistir, configure `VAULT_REPOSITORY` e um `VAULT_TOKEN` temporário no ambiente protegido e use `--require-storage`. No Actions, um App dedicado emite o token de armazenamento por job; veja [configuração e ativação](docs/private-storage.md#configuração-e-ativação). Não coloque credenciais em comandos ou arquivos versionados.

Para preparar o modelo local e conferir os três exemplos bilíngues:

```sh
python3 -m pip install -r requirements/semantic.txt
python3 -B collector/semantic_filter.py --prepare .semantic-model
SEMANTIC_MODEL_DIR=.semantic-model python3 -B collector/semantic_smoke.py
```

Defina `SEMANTIC_MODEL_DIR=.semantic-model` também no ambiente da coleta privada. Os arquivos públicos do modelo são baixados; os textos privados não são enviados a uma API de IA. Os exemplos bilíngues não medem precisão no acervo real.

## Documentação

[Preparação para agentes](docs/agent-readiness.md): piloto por tarefas reais, conferência de execuções, gateway autenticado e painel privado.

| Guia | Para quê |
| --- | --- |
| [Operação completa](docs/operations.md) | Orçamentos, evidências, modelo, limitações e comandos de recuperação |
| [Armazenamento privado](docs/private-storage.md) | Configuração, contratos de dados e privacidade |
| [Exploração](docs/exploration.md) | Perguntas, mecanismos e critérios de pesquisa |
| [Referências técnicas](docs/references.md) | Fontes e licenças estudadas na implementação |
| [Pesquisa da operação](docs/operation-research.md) | Cobertura, leitura aprofundada e comparação com os consumidores |

O código minerado não é executado automaticamente. A coleta não altera os produtos consumidores. Snapshots e histórico Git permitem recuperação verificável, mas não são backup externo ao GitHub.
