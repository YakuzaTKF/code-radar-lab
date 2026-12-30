# Operação contínua com execução limitada

O Code Radar Lab continua como único coletor. O cadenciador mantém uma sucessão de execuções limitadas, com intervalo nominal de quinze minutos; os crons existentes de coleta e supervisão continuam como recuperação independente. O GitHub pode atrasar cron e filas: esta configuração não é garantia de tempo real ou SLA.

A coleta mantém o grupo de concorrência `public-discovery`, sem cancelar a execução ativa. Antes de testes, modelo ou credenciais do acervo, uma admissão consulta apenas metadados públicos de execuções. Se outra coleta estiver ativa ou uma tentativa real terminou dentro da janela de quinze minutos contada do seu início, a duplicata encerra sem coletar. Uma rodada adiada por essa própria admissão não reinicia a janela: seus passos são conferidos por metadados de jobs, sem ler logs. Histórico incompleto, dono não confirmado ou erro de API falham sem admitir trabalho. Uma tentativa que falhou também respeita a janela; não há repetição rápida ilimitada.

O monitor passa a verificar toda coleta admitida para a qual o token temporário do acervo foi emitido, inclusive manual e cron. Isso complementa o watchdog independente e a verificação de integridade e restauração existentes. Uma rodada adiada não atualiza heartbeat nem transforma dados antigos em novos. Falta de quota continua aguardando a reposição; não há troca de conta ou aumento de orçamento.

O recibo público de saúde considera a última conclusão relevante: falha recente não pode ser escondida por sucesso anterior nem por retry ainda na fila. Cancelamentos esperados dos sucessores do cadenciador não apagam o sucesso anterior. O recibo continua restrito à saúde dos workflows; o estado real do acervo é conferido pelo heartbeat e monitor privados.

## Operação e recuperação

- Acompanhe coleta, cadenciador, watchdog e recibo de saúde em Actions. A fila de um sucessor do cadenciador é esperada; cancelamento de um sucessor substituído não comprova falha da coleta.
- Confirme gravação pelo heartbeat com o mesmo ID de execução: `stage=private_storage_write` e `status=saved`. Compare com `monitor-status.json`; um workflow verde isoladamente não prova acervo atualizado.
- Se houver indisponibilidade semântica, a coleta pode preservar material em modo degradado e terminar com alerta. O próximo ciclo tenta novamente dentro dos mesmos limites.
- Para pausa deliberada, `config/collection-clock.json` com `enabled=false` passa a impedir também a admissão da coleta nativa. A recuperação de inatividade respeita workflows desativados manualmente ou por política.
- Não reexecute uma mutação de resultado desconhecido. Confira a execução e a gravação antes de solicitar outra tentativa. Não remova travas nem substitua checkpoints para produzir sinal verde.

Permanecem os limites existentes: orçamento padrão de 225 requisições por rodada, até 20 minutos por coleta, leases limitadas do cadenciador, modelo fixado e armazenamento privado. Não há um segundo coletor, novo serviço pago ou ampliação de permissões.
