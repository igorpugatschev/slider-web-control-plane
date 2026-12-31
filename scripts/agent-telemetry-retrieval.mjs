#!/usr/bin/env node
// Model-facing запись факта выборки контекста: только ID, хеши, счётчики и задержка.
// Текст запроса, пути и содержимое записей не принимаются и не попадают в событие.
import { randomUUID } from 'node:crypto';
import core from './lib/agent-telemetry.cjs';
import next from './lib/agent-telemetry-next.cjs';

const args = process.argv.slice(2);
const option = (name) => args[args.indexOf(name) + 1];
const state = args.includes('--state-dir') ? option('--state-dir') : core.DEFAULT_STATE;
const callId = args.includes('--call-id') ? option('--call-id') : randomUUID();

try {
  const sourceId = option('--source-id');
  const queryHash = option('--query-hash');
  const resultCount = Number(option('--result-count'));
  const latencyMs = Number(option('--latency-ms'));
  const status = option('--status');
  const session = option('--session');
  const channel = option('--channel') || 'other';
  const operation = args.includes('--operation') ? option('--operation') : undefined;
  const version = args.includes('--version') ? option('--version') : undefined;
  const rag = {};
  if (operation !== undefined) {
    if (channel !== 'qa-knowledge' || !['rag_search', 'rag_context', 'rag_explore', 'rag_affected'].includes(operation)
        || (version !== undefined && !/^[a-f0-9]{64}$/.test(version))) throw new Error('INVALID_RETRIEVAL');
    for (const key of ['chars', 'reused', 'gaps', 'scip']) {
      const flag = `--rag-${key}`;
      if (!args.includes(flag)) continue;
      const n = Number(option(flag));
      if (!Number.isSafeInteger(n) || n < 0 || (key === 'scip' && n > 1)) throw new Error('INVALID_RETRIEVAL');
      rag[key] = n;
    }
  }
  if (!state || state.startsWith('--')
    || !/^[a-zA-Z0-9._:-]{1,128}$/.test(sourceId || '')
    || !/^[a-f0-9]{64}$/.test(queryHash || '')
    || !Number.isSafeInteger(resultCount) || resultCount < 0
    || !Number.isFinite(latencyMs) || latencyMs < 0
    || !['completed', 'error', 'unknown', 'cancelled'].includes(status)
    || !/^ses_[a-zA-Z0-9]+$/.test(session || '')
    || !/^[a-zA-Z0-9-]{1,128}$/.test(callId)
    || !['slider-context', 'graphify', 'qa-docs', 'qa-knowledge', 'filesystem', 'other'].includes(channel)) {
    throw new Error('INVALID_RETRIEVAL');
  }
  // Разовая запись не запускает очистку истории.
  const collector = next.createCollector({ directory: process.cwd(), stateDir: state, maintainStorage: false });
  if (!collector.enabled) throw new Error('COLLECTOR_DISABLED');
  const result = collector.record({
    type: 'context.retrieval', sessionID: session, callID: callId, sourceID: sourceId,
    queryHash, resultCount, durationMs: latencyMs, status, channel,
    ...(operation ? { operation, version, rag } : {}),
  });
  collector.close();
  console.log(JSON.stringify({ status: result, event_type: 'context.retrieval', call_id: callId }));
  if (result !== 'INSERTED' && result !== 'DUPLICATE') process.exitCode = 1;
} catch (error) {
  console.log(JSON.stringify({ status: 'FAILED', reason: error.message }));
  process.exitCode = 1;
}
