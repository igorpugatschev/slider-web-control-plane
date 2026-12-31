// Сверка только фактов выполненных инструментов; тексты и outputs не копируются.
export async function reconcileSession({ sessionID, collector, requestPage, maxPages = 3 }) {
  if (!/^ses_[a-zA-Z0-9_-]{1,120}$/.test(sessionID) || !Number.isInteger(maxPages) || maxPages < 1 || maxPages > 3) throw new Error('HISTORY_ARGUMENT');
  if (!collector.enabled) return { status: 'DISABLED', completeness: 'NOT_VERIFIED' };
  const counts = { pages: 0, inserted: 0, duplicates: 0, failed: 0, skipped: 0 };
  const seen = new Set();
  let cursor;
  for (let page = 0; page < maxPages; page += 1) {
    const result = await requestPage({ sessionID, cursor, limit: 20 });
    if (!Array.isArray(result?.data) || result.data.length > 20) throw new Error('HISTORY_PAGE');
    counts.pages += 1;
    for (const message of result.data) {
      if (message.type !== 'assistant' || !Array.isArray(message.content)) continue;
      for (const tool of message.content) {
        if (tool.type !== 'tool') continue;
        if (tool.executed !== true || typeof tool.id !== 'string' || !['completed', 'error'].includes(tool.state?.status)) {
          counts.skipped += 1; continue;
        }
        const base = { sessionID, callID: tool.id, tool: tool.name, sourceKind: 'history' };
        const events = [];
        if (Number.isFinite(tool.time?.ran)) events.push({ ...base, type: 'tool.started', occurredAt: tool.time.ran });
        events.push({ ...base, type: 'tool.finished', status: tool.state.status, occurredAt: tool.time?.completed });
        // Вход skill содержит только разрешённое имя; normalize отбрасывает неизвестные имена.
        if (tool.name === 'skill' && tool.state.status === 'completed') events.push({ ...base, type: 'skill.loaded',
          skill: tool.state.input?.name || tool.state.input?.id, occurredAt: tool.time?.completed });
        for (const event of events) {
          const outcome = collector.record(event);
          if (outcome === 'INSERTED') counts.inserted += 1;
          else if (outcome === 'DUPLICATE') counts.duplicates += 1;
          else counts.failed += 1;
        }
      }
    }
    cursor = result.cursor?.next;
    if (cursor == null) return { status: counts.failed ? 'PARTIAL' : 'BOUNDED_COMPLETE', ...counts, completeness: 'NOT_VERIFIED' };
    if (typeof cursor !== 'string' || cursor.length > 4096 || seen.has(cursor)) throw new Error('HISTORY_CURSOR');
    seen.add(cursor);
  }
  return { status: 'PAGE_LIMIT', ...counts, completeness: 'NOT_VERIFIED' };
}
