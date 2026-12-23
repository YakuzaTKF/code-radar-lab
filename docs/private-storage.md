# Armazém privado

O motor da coleta diária roda no repositório público. O armazém privado recebe JSON pela API do GitHub e não precisa executar Actions. Isso mantém código reutilizável público e configuração/resultados reservados.

No armazém, mantenha `profiles.json`, com 1 a 20 perfis. Cada perfil usa um `id` genérico, palavras-chave, fontes explícitas opcionais e a referência do consumidor, se desejado. Não envie esses valores para o catálogo público.

A coleta pública é ampla e genérica. As consultas privadas dos perfis não são executadas no workflow público; o roteamento privado aplica palavras-chave e fontes ao conjunto descoberto. Para ampliar a descoberta sem expor interesses de um consumidor específico, adicione assuntos genéricos ao catálogo público.

Saídas:

- `data/catalog.json`: análise por assunto, falhas, avisos e contextos por fonte.
- `data/harvest-state.json`: snapshots e contextos para reaproveitamento na próxima rodada.
- `data/profiles/<id>/candidates.json`: fila separada do consumidor correspondente.

Decisões e adaptações continuam em `decisions/` e `bundles/`; o coletor não altera esses diretórios nem os repositórios consumidores. Um contexto não é uma aprovação de integração.

Configure o token com acesso apenas ao armazém e Contents: read/write, com validade limitada. A consulta de fontes usa o token padrão do workflow, separado. O cliente de armazenamento rejeita destino público e caminhos fora de `data/*.json`, preserva outros arquivos e rejeita atualização concorrente em vez de forçar o histórico.

Os logs públicos mostram contagens e o resultado da persistência. Nenhum artifact é enviado. Não adicione passos de debug que imprimam variáveis, dados do armazém, respostas HTTP ou tokens. O branch padrão contém código com acesso à credencial: revise mudanças antes de executá-las.
