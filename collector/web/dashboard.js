'use strict';
const el = id => document.getElementById(id);
async function request(action) {
  el('message').textContent = 'Consultando…';
  el('results').textContent = '';
  el('metrics').replaceChildren();
  const body = {profile: el('profile').value, pillar: el('pillar').value};
  if (action === 'query') body.question = el('question').value;
  try {
    const response = await fetch('/v1/' + action, {method: 'POST', cache: 'no-store',
      headers: {'Content-Type': 'application/json', Authorization: 'Bearer ' + el('token').value},
      body: JSON.stringify(body)});
    if (!response.ok) throw new Error('request_failed');
    const result = await response.json();
    if (action === 'status') {
      const rows = [['Saúde do serviço compartilhado', result.service?.status],
        ['Alertas do serviço', result.service?.alert_count],
        ['Segundos desde última gravação do acervo', result.service?.last_private_save_age_seconds],
        ['Referências recentes', result.fresh_references], ['Citações divergentes', result.citation_mismatches],
        ['Tarefas observadas', result.task_observations], ['Tarefas sem evidência', result.unanswered_tasks],
        ['Execuções verificadas', result.verified_trials], ['Pares verificados', result.verified_pairs],
        ['Regressões nos pares', result.regressions], ['Economia de tokens', result.token_savings],
        ['Precisão de recuperação', result.retrieval_precision],
        ['Consultas nesta sessão de serviço', result.gateway?.requests],
        ['Latência p95 das últimas 100 consultas (ms)', result.gateway?.p95_ms_last_100],
        ['Limite de consultas por minuto', result.gateway?.requests_per_minute_limit],
        ['Custo financeiro', result.gateway?.billing_cost], ['Última geração do índice', result.generated_at],
        ['Avaliação corresponde ao corpus', result.task_evaluation_matches_corpus ? 'Sim' : 'Não confirmado']];
      for (const [label, value] of rows) {
        const tr = document.createElement('tr');
        for (const text of [label, value ?? 'Não medido']) {
          const td = document.createElement('td'); td.textContent = String(text); tr.appendChild(td);
        }
        el('metrics').appendChild(tr);
      }
    } else el('results').textContent = JSON.stringify(result, null, 2);
    el('message').textContent = 'Consulta concluída. Referências exigem validação no projeto.';
  } catch (_) { el('message').textContent = 'Consulta indisponível. Confira a conexão, credencial e o escopo autorizado.'; }
}
el('status').onclick = () => request('status');
el('query').onclick = () => request('query');
el('clear').onclick = () => { el('token').value = ''; el('results').textContent = ''; el('metrics').replaceChildren(); el('message').textContent = ''; };
