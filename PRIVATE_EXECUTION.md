# Execução privada

Mantenha o orquestrador e a configuração em um repositório privado independente. O coletor público não precisa conhecer o nome desse repositório nem os destinos.

O workflow privado deve verificar `github.event.repository.private`, usar uma versão do coletor fixada pelo SHA completo, executar testes e só então coletar. Use `GITHUB_TOKEN` com leitura para consultar fontes públicas; conceda escrita apenas ao passo/job responsável por salvar resultados no próprio armazém. Não conceda tokens dos consumidores ao coletor.

Agendamento sugerido: uma rodada diária. O manifest informa falhas e resultados parciais. Persistir `data/` no próprio Git privado evita depender da expiração de artifacts. Guarde decisões de aceite/rejeição em `decisions/`, separado da saída gerada. Uma futura integração deve ler apenas decisões aprovadas e criar propostas revisáveis no consumidor correspondente.

Para cada perfil, registre localmente `id`, `target_repository`, `keywords`, `queries`, `seeds` e `allowed_licenses`. O campo `target_repository` documenta o vínculo, mas o coletor não consulta nem escreve nesse destino. Perfil novo exige nova configuração privada; exemplos públicos usam somente nomes fictícios.

Não habilite coleta social em jobs de forks ou no repositório público. O adaptador X é opt-in; a API pode cobrar e aplicar limites próprios. Use secrets do armazém, nunca variáveis públicas, e limite gastos no painel do provedor. Configure consultas por assunto e/ou por `conversation_id`.
