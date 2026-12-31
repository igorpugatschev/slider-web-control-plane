// Один вызов чтения или поиска — одно обращение. Текст и идентификаторы наружу не выходят.
export function sourceMetrics(events) {
  const reads = new Map(), finished = new Map(), seen = new Set();
  const add = (field, n = 1) => { result[field] = (result[field] ?? 0) + n; };
  const result = { source_reads: 0, repeat_reads: 0, unversioned_reads: 0,
    opaque_calls: 0, source_errors: 0, source_ms: 0, untimed_reads: 0 };
  for (const { type, payload: p } of events) {
    const key = p.call_id ? `${p.session_id}:${p.call_id}` : Symbol();
    if (type === 'tool.finished') finished.set(key, p);
    if (type === 'context.read' || type === 'context.retrieval') reads.set(key, p);
  }
  for (const [key, tool] of finished) {
    // Размер пакета не доказывает, сколько источников прочитано внутри команд.
    for (const field of ['batch_queries', 'batch_commands']) {
      if (Number.isSafeInteger(tool[field]) && tool[field] >= 0) result[field] = (result[field] ?? 0) + tool[field];
    }
    if (reads.has(key)) continue;
    if (['read', 'read_file', 'read_ex', 'grep', 'glob', 'webfetch', 'websearch', 'ctx_search', 'ctx_index', 'ctx_resume'].includes(tool.tool)) {
      reads.set(key, tool);
    } else if (['other', 'execute', 'shell', 'ctx_execute', 'ctx_batch', 'exec_command', 'js', 'multi_tool_use.parallel'].includes(tool.tool)) {
      result.opaque_calls++;
      if (['ctx_execute', 'ctx_batch', 'execute'].includes(tool.tool)) add(`opaque_${tool.tool}`);
    }
  }
  for (const [key, p] of reads) {
    const tool = finished.get(key);
    const ms = tool?.duration_ms ?? p.duration_ms;
    if (Number.isFinite(ms)) result.source_ms += ms;
    else result.untimed_reads++;
    result.source_reads++;
    const status = p.status ?? tool?.status;
    const rag = p.channel === 'qa-knowledge' && ['rag_search', 'rag_context', 'rag_explore', 'rag_affected'].includes(p.rag_operation);
    if (rag) {
      add(`${p.rag_operation}_calls`);
      if (status === 'completed') {
        add(`${p.rag_operation}_completed`);
        if (Number.isFinite(ms)) add('rag_ms', Math.round(ms));
        for (const field of ['result_count', 'rag_chars', 'rag_reused', 'rag_gaps', 'rag_scip']) {
          if (Number.isSafeInteger(p[field]) && p[field] >= 0) add(field === 'result_count' ? 'rag_items' : field, p[field]);
        }
        if (!p.result_count) add('rag_empty');
      } else add('rag_errors');
    }
    if (status && status !== 'completed') { result.source_errors++; continue; }
    if (!p.source_id || !p.context_version) { result.unversioned_reads++; continue; }
    const id = JSON.stringify([p.worktree_id, p.source_id, p.offset, p.limit, p.context_version,
      rag ? p.query_hash : null]);
    if (seen.has(id)) {
      result.repeat_reads++;
      if (rag) add('rag_repeats');
    }
    seen.add(id);
  }
  result.source_ms = Math.round(result.source_ms);
  return result;
}

// Отсутствие квитанции не доказывает недоступность инструмента у клиента.
export function pilotReport(metrics) {
  const tools = {};
  for (const name of ['rag_explore', 'rag_affected']) {
    tools[name] = metrics[`${name}_completed`] ? 'OBSERVED'
      : metrics[`${name}_calls`] ? 'ERROR_ONLY' : 'NOT_OBSERVED';
  }
  const gaps = [];
  for (const field of ['truncated', 'opaque_calls', 'prebind_reads', 'prebind_opaque_calls',
    'source_errors', 'unversioned_reads', 'untimed_reads']) {
    if (metrics[field]) gaps.push(field);
  }
  if (!metrics.source_reads) gaps.push('no_reads');
  if (metrics.tool_started !== metrics.tool_calls) gaps.push('unpaired_tools');
  if (!Number.isFinite(metrics.tokens?.input)) gaps.push('missing_input_tokens');
  return { tools, gaps, status: gaps.length ? 'PARTIAL' : 'REVIEW_REQUIRED',
    token_scope: 'whole_phase', quality_review_required: true };
}
