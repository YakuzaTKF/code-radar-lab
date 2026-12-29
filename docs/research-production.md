# Produção contínua de evidências

O coletor distribui o orçamento existente entre análise de fontes e leitura de código. A agenda e o relógio de continuidade permanecem com intervalo de quinze minutos e orçamento padrão de 225 chamadas principais por rodada. O limite disponível é conferido antes da coleta; esperas ou adiamentos por cota não são novas entregas.

## Cinco mudanças

| Frente | Comportamento |
| --- | --- |
| Orçamento | Reserva 45% das chamadas principais disponíveis depois da descoberta para contextos. Análises usam lotes de seis fontes, com três workers; o teto total continua obrigatório, incluindo retries. Remove o limite de quatro contextos por lote. |
| Tarefas reais | Perguntas sem referência, com avaliação vinculada ao mesmo corpus anterior, dão prioridade aos caminhos da frente correspondente. O isolamento entre produtos e frentes permanece obrigatório. |
| Leitura aprofundada | Pacotes direcionados mantêm até oito arquivos de código e até 48 mil caracteres no total, incluindo a leitura limitada de notices. Priorizam um teste relacionado e até dois módulos Python locais existentes. Não instalam nem executam dependências pesquisadas. |
| Quarentena | Mantém até 60 trabalhos privados; uma faixa de até oito fontes por rodada tenta caminhos ainda não examinados. Cada fonte respeita cooldown de uma hora e cada trabalho tem até três tentativas por revisão/mecanismo/frente e versão do pacote. Bloqueios de licença, instruções suspeitas e outros bloqueios fortes não entram nessa faixa. |
| Rendimento útil | Registra evidências novas, perguntas atendidas, regressões nas mesmas consultas, cobertura acumulada e divisão das chamadas. Repetir os mesmos trechos em outro commit não conta como evidência nova. |

As tentativas da quarentena voltam à mesma triagem semântica e aos mesmos checks de citações. Uma fonte ausente da rodada não é declarada resolvida. Alteração de revisão encerra o trabalho antigo como substituído; uma nova rejeição pode criar trabalho da nova revisão. A fila não aprova adoção nem reduz limiares.

O histórico de tentativas fica separado da fila ativa, limitado a 5.000 chaves por sete dias. A rotação dos 60 trabalhos ativos não zera o contador. Caminhos que sustentavam consultas atendidas no corpus anterior são priorizados para nova leitura quando a fonte permanece no mesmo commit; essa prioridade não preserva uma aprovação antiga nem dispensa a triagem atual.

Um pedido explícito de caminhos posterior à última observação da fonte pode aprofundar uma análise recente quando esses arquivos ainda não estão no contexto. Após a nova observação, ou se os arquivos já estiverem presentes, a prioridade excepcional termina. A regra não remove o cooldown de uma fonte vazia ou indisponível.

Um empacotamento indisponível é tentado somente uma vez por fonte na mesma rodada. Quando todos os contextos elegíveis da onda anterior já foram tentados, a reserva não utilizada pode voltar à análise de fontes, mantendo até onze chamadas para um próximo pacote. O teto total continua obrigatório. Uma interrupção por cota durante a leitura do CI adia a fonte em vez de publicar uma observação incompleta como nova análise.

## Cache e rastreabilidade

Árvores e contextos do cache são comprimidos sem perda, com leitura compatível com snapshots anteriores. O teto de 1,4 MB permanece; bytes reconstruíveis ainda podem ser eliminados quando necessário. Arquivos arquivados continuam preservados separadamente. A descompressão verifica tamanho, término do fluxo e dados extras.

A mudança de seleção usa a versão 5 do pacote, portanto contextos antigos podem exigir nova leitura inicialmente. As métricas distinguem árvores disponíveis ou eliminadas, contextos disponíveis, reaproveitamento no mesmo commit e reaproveitamento de blobs entre commits. Nenhum reaproveitamento certifica qualidade semântica.

## Arquivos privados

- `data/research-productivity.json`: biblioteca acumulada, ledger de até 5.000 identidades de evidência e observações das mesmas consultas. A primeira medição inicializa o ledger; não representa produção nova de uma única rodada. Identidades incluem produto, frente, fonte, mecanismo e hashes dos trechos. Não é contagem única de todo o histórico.
- `data/research-reinvestigation.json`: fila, razões, revisão exata, tentativas, cooldown e estados de resolução.
- `data/research-measurements.json`: rendimento e uso de chamadas da rodada.
- `data/collection-metrics.json`: contadores diários de chamadas, evidências novas e mudanças no atendimento das tarefas.
- `data/runs/`: observações vinculadas a cada coleta concluída.

O indicador por minuto usa somente o tempo de descoberta/análise/empacotamento. Exclui inferência semântica e gravação privada; não é throughput ponta a ponta. O atendimento de uma consulta indica presença de referências, sem certificar que sejam corretas ou que melhorem o produto. As comparações reais com e sem RAG continuam separadas.

## Validação offline

### Cobertura de navegação e mídia web

O agendamento também prioriza frentes sem cartões frescos, mesmo quando ainda não
há pergunta de tarefa cadastrada. Essa prioridade usa o perfil e a frente existentes;
não fabrica consultas reais, rótulos de precisão nem aprovação de fontes. A faixa de
alvos continua limitada e respeita os cooldowns e o orçamento total.

Os mecanismos de reprodução de mídia, navegação acessível e busca de documentos
possuem vocabulário e âncoras de implementação próprios. Isso evita depender apenas
de mecanismos genéricos de qualidade, permissões e cache para essas frentes. Novos
alvos ainda precisam apresentar código, licença, CI e relevância na mesma passagem;
os limiares semânticos não foram reduzidos para preencher índices.

O pacote versão 6 reconhece módulos `.mjs` e `.cjs`, preservando as exclusões de
bundles minificados, código gerado, diretórios de build e arquivos sensíveis.
Referências novas e utilidade só são declaradas após a coleta e a avaliação real.

Na fila sintética de 60 fontes, com o mesmo orçamento de 225 chamadas e as mesmas respostas locais, o agendador anterior produziu 10 pacotes e analisou 46 fontes. O novo produziu 25 pacotes e analisou 31 fontes, usando 224 chamadas: mais orçamento foi dirigido à leitura de evidências. Esse ensaio compara a distribuição de chamadas, usa fixtures e não comprova rendimento ou qualidade no acervo real.

Os testes exercitam reserva sob concorrência, teto físico de chamadas, persistência/releitura do cache, contexto comprimido inválido, prioridade por corpus/frente, limites da reinvestigação, escolha de testes relacionados, dependências locais e deduplicação das medições. O efeito real deve ser conferido nas próximas coletas privadas, incluindo regressões das consultas e qualidade das evidências.

