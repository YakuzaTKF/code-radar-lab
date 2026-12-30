# Recuperação, contexto e avaliações

O coletor central e o acervo privado continuam os mesmos. As consultas não enviam perguntas ou trechos privados a provedores externos. O encoder e seu modelo permanecem fixados; não foi adicionado reranker.

## Falhas do encoder

A recuperação confere a quantidade de vetores e valida a similaridade. Retorno parcial, dimensão incompatível, vetor zero ou não finito limpam todas as pontuações semânticas da chamada e acionam o fallback BM25 explícito. A resposta não inclui a exceção ou texto privado. Não se mistura uma parte de pontuações semânticas válidas com outra parte incompleta.

## Memória e concorrência

O cache local mantém até 1.024 embeddings em LRU. A capacidade limita o que fica retido entre chamadas, não o número de resultados de uma chamada: entradas repetidas e chamadas maiores que o cache preservam ordem e resultados. Inferência continua em lotes de até dezesseis. O acesso compartilhado é serializado para reaproveitar trabalho e evitar disputa entre consultas. Não há cache persistido com perguntas privadas.

## Aproveitamento do contexto

O orçamento inclui metadados, diagnóstico e contagem final de caracteres. Quando um cartão completo não cabe, o motor pode omitir passagens secundárias inteiras e informa `context_evidence_omitted`. Preserva os identificadores pedidos e os símbolos exatos que sustentaram o ranking. Usa similaridade por passagem quando disponível e BM25 como desempate; não recorta bytes de uma citação nem inventa linhas. Uma resposta continua podendo abster-se se nenhuma evidência suficiente couber.

Cartões que repetem exatamente as mesmas passagens já entregues não ocupam outra vaga. Essa deduplicação considera fonte, commit, arquivo, linhas e hash; não combina fontes ou revisões diferentes. O índice original não é modificado pela consulta. A validação também confere a linha final de cada passagem contra seu texto.

## Comparações que permanecem válidas

`library_eval.py` informa quantos casos ainda são comparáveis e por quê. Referência ausente, commit alterado, evidência vencida, política antiga ou rótulo fora do pilar não entram como exemplos positivos válidos. O resultado distingue avaliação completa para os rótulos fornecidos, parcial e sem casos comparáveis; uma média parcial não representa a amostra inteira.

O campo antigo `label_revision_mismatch_cases` permanece por compatibilidade. `noncomparable_case_count` e `noncomparable_reasons` descrevem os motivos mais amplos. Nenhum rótulo é reescrito automaticamente para melhorar pontuações.

O piloto exige o mesmo manifesto, corpus, digest dos rótulos e conjunto de casos comparáveis nos dois braços. Isso impede que uma mudança de rótulos ou o vencimento das fontes seja apresentado como ganho do motor. Rótulos do assistente e ausência de medidas reais de produto continuam explícitos.

## Validação

```sh
PYTHONPATH=collector:tests python3 -B -m unittest test_retrieval_resilience test_library test_library_upgrade test_semantic -v
PYTHONPATH=collector python3 -B -m unittest discover -s tests
```

Os testes incluem falhas parciais, chamadas concorrentes, expulsão do cache, descarte de passagens sob orçamento, proteção de identificadores, citações, casos vencidos e comparações com rótulos divergentes. Medidas de relevância em corpora privados devem permanecer no acervo privado. Disponibilidade de contexto, testes de contrato e passagem de CI não certificam precisão de produção ou benefício no produto.
