# Research desk

The collector produces research suggestions, never product changes. It combines focused research with open exploration. It does not call an AI provider, run downloaded software, execute community content, or treat a social signal as verified implementation evidence.

## Discovery

Set `exploration.enabled` to true in the public catalog. Two generic mechanism queries rotate hourly: durable state, bounded work, quality feedback, observable events, explicit contracts and safe interaction. These queries have no star threshold and contain no private project text. Existing focused queries remain available.

Within the existing repository budget, one quarter of slots is reserved for exploratory sources when available. Previously unseen or older observations go first. Up to two of the context slots can serve mechanism research. Unused slots return to focused research. The existing API, file, storage and execution limits still apply.

Private domains continue to filter focused routing. A mechanism from another domain can separately survive as an exploratory question when at least two terms connect it to a project pillar and regular implementation paths support the mechanism. This is an analogy to investigate, not evidence of compatibility or benefit.

## Private intake and memory

Optional `data/research-leads.json` is a JSON array with at most 30 objects:

```json
[{"url":"https://news.ycombinator.com/item?id=123","source_repo":"example/source","mechanism":"durable-state","summary":"A clue to investigate, not a verified claim.","observed_at":"2026-12-23T00:00:00Z"}]
```

Allowed origin hosts are github.com, news.ycombinator.com and arxiv.org. URLs cannot contain credentials, ports or fragments. Hacker News links must have exactly the form `https://news.ycombinator.com/item?id=<positive integer>`; other hosts cannot have query strings. The enabled Hacker News adapter also supplies bounded public leads, with manual leads taking priority in the combined 30-lead budget. Only the explicit repository name enters discovery; the public-source gate still applies. The origin URL and summary are never executed, fetched or sent to public search. Lead freshness is 30 days. A social comment is provenance, not corroboration. Missing or oversized source evidence stays unresolved.

Optional `data/research-decisions.json` is an array with at most 200 decisions:

```json
[{"profile":"example","source_repo":"example/source","mechanism":"durable-state","commit":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","decision":"reject","reason":"The project already implements this mechanism.","observed_at":"2026-12-23T00:00:00Z","valid_days":30}]
```

Decisions are reject, watch, study or trial; no value authorizes integration. A rejection suppresses exactly that project/source/mechanism/commit for 1–90 days. A changed commit or expired observation reopens research. Future observations never suppress a result. The collector reads decisions but never overwrites them or invents reviewer feedback.

## Suggestions

`data/research-opportunities.json` contains up to twelve hypotheses per project and a diverse shortlist. Each card identifies the exact source commit, mechanism, suggested source paths, project need, existing bottleneck links, evidence level, contradictory signals, risks, review questions and a small experiment with acceptance criteria. Source excerpts are labeled as available, not semantically verified. A green source CI check does not test the consumer. License and reference-only restrictions remain visible.

`data/research-brief.json` contains at most three suggestions across projects, with a reserved exploratory question when available. It includes coverage failures and blockers rather than presenting an incomplete run as success. Selection checks compatible sets across saved alternatives so an early conflict does not discard a possible three-project brief. Neither project shortlists nor the global brief repeat a source or mechanism; the global brief also avoids repeating projects. Exploration retains a reserved question when available. There may be fewer than three ideas when these constraints require it. The owner is not required to read a long report.

The review asks whether the current project already solves the need, what contradicts the hypothesis, whether a smaller alternative exists, and whether expected benefit justifies maintenance and risk. The automated cards are explicit templates and heuristics. An agent or reviewer must inspect actual source and consumer behavior before asserting that a mechanism works or proposing implementation. No experiment is launched automatically.

