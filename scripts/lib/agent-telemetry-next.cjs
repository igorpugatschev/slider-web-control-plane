// Collector v2 с совместимой схемой хранения и явным контрактом разрешённых полей.
const fs = require('node:fs');
const path = require('node:path');
const crypto = require('node:crypto');
const core = require('./agent-telemetry.cjs');
const { normalizeFlow } = require('./agent-telemetry-qa-flow.cjs');
const digest = value => crypto.createHash('sha256').update(String(value)).digest('hex');
const extraTypes = new Set(['usage.snapshot', 'usage.auxiliary', 'retry.scheduled',
  'permission.asked', 'permission.replied', 'permission.evaluated', 'compaction.started', 'compaction.failed', 'collector.degraded',
  'model.started', 'model.streamed', 'model.finished', 'model.failed', 'session.context', 'qa.receipt',
  'qa.phase.entered', 'qa.phase.exited', 'qa.outcome']);
const ordinaryTypes = new Set(['collector.attached', 'session.started', 'session.ended', 'session.compacted',
  'user.message', 'tool.started', 'tool.finished', 'skill.loaded', 'context.read', 'context.retrieval',
  'router.calculated', 'router.emitted', 'router.suppressed', 'router.delivered']);
const oneOf = (value, choices) => choices.includes(value) ? value : 'unknown';
const nonnegative = value => Number.isFinite(value) && value >= 0 ? value : null;
const boundedText = (value, max = 120) => typeof value === 'string' && value.trim() ? value.trim().slice(0, max) : null;
const boundedCount = value => Number.isSafeInteger(value) && value >= 0 ? value : null;
const sha = value => typeof value === 'string' && /^[a-f0-9]{40,64}$/i.test(value) ? value.toLowerCase() : null;

function normalizeQaReceipt(event, value) {
  if (event.receiptSource !== 'explicit_controller' || !event.receipt || typeof event.receipt !== 'object') throw new Error('QA_RECEIPT');
  const receipt = event.receipt;
  const run = boundedText(receipt.qa_run_id || event.qaRunId, 96);
  const task = boundedText(receipt.task_id || event.taskId, 12);
  const phase = oneOf(receipt.phase || event.phase, ['context-review', 'testing', 'stage-regression', 'analysis', 'implementation', 'verification']);
  const status = oneOf(receipt.status, ['PASS', 'FAIL', 'BLOCKED', 'WAITING', 'NOT_APPLICABLE', 'FUNCTIONAL_PASS', 'READY_FOR_MERGE']);
  const intermediate = ['FUNCTIONAL_PASS', 'READY_FOR_MERGE'].includes(status);
  if (intermediate && (phase !== 'testing' || receipt.verdict != null)) throw new Error('QA_RECEIPT');
  if (!run || !/^[A-Za-z0-9][A-Za-z0-9._:-]{0,95}$/.test(run) || !task || !/^[1-9][0-9]{0,11}$/.test(task) || phase === 'unknown' || status === 'unknown') throw new Error('QA_RECEIPT');
  value.qa_run_id = run; value.task_id = task; value.phase = phase; value.binding_source = 'explicit_controller';
  value.qa_receipt_source = 'explicit_controller'; value.qa_status = status;
  value.qa_active_skill = boundedText(receipt.active_skill, 64);
  value.qa_prompt_refs = Array.isArray(receipt.prompt_refs)
    ? [...new Set(receipt.prompt_refs.map(ref => boundedText(ref, 96)).filter(Boolean))].slice(0, 12)
    : [];
  if (receipt.flow !== undefined) value.qa_flow = normalizeFlow(receipt.flow);
  const candidate = receipt.candidate && typeof receipt.candidate === 'object' ? receipt.candidate : {};
  const environment = receipt.environment && typeof receipt.environment === 'object' ? receipt.environment : {};
  value.qa_candidate = Object.fromEntries(['frontend_sha', 'backend_sha', 'build_id', 'deployed_sha'].map(key => [key, sha(candidate[key]) || boundedText(candidate[key], 120)]).filter(([, item]) => item));
  value.qa_environment = Object.fromEntries(['browser', 'browser_version', 'os', 'viewport', 'deployment'].map(key => [key, boundedText(environment[key])]).filter(([, item]) => item));
  const coverage = receipt.coverage && typeof receipt.coverage === 'object' ? receipt.coverage : {};
  value.qa_coverage = Object.fromEntries(['planned', 'executed', 'passed', 'failed', 'blocked', 'not_tested'].map(key => [key, boundedCount(coverage[key])]).filter(([, item]) => item !== null));
  const findings = receipt.findings && typeof receipt.findings === 'object' ? receipt.findings : {};
  value.qa_findings = Object.fromEntries(['confirmed_bugs', 'observations', 'oracle_gaps', 'tool_blockers'].map(key => [key, boundedCount(findings[key])]).filter(([, item]) => item !== null));
  value.qa_oracle_sources = Array.isArray(receipt.oracle_sources) ? [...new Set(receipt.oracle_sources.filter(item => ['requirements', 'figma', 'independent_user_invariant', 'implementation_only'].includes(item)))].slice(0, 8) : [];
  const developerTests = receipt.developer_tests && typeof receipt.developer_tests === 'object' ? receipt.developer_tests : {};
  value.qa_developer_tests = { observed: developerTests.observed === true, used_for_test_design: developerTests.used_for_test_design === true,
    counted_as_qa_coverage: developerTests.counted_as_qa_coverage === true, counted_as_oracle: developerTests.counted_as_oracle === true,
    counted_as_verdict_evidence: developerTests.counted_as_verdict_evidence === true };
  value.qa_interventions = Object.fromEntries(['user_corrections', 'scope_corrections', 'oracle_corrections', 'permission_waits'].map(key => [key, boundedCount((receipt.interventions || {})[key])]).filter(([, item]) => item !== null));
  value.qa_retries = Object.fromEntries(['technical', 'methodological'].map(key => [key, boundedCount((receipt.retries || {})[key])]).filter(([, item]) => item !== null));
  value.qa_skill_effects = Array.isArray(receipt.skill_effects) ? receipt.skill_effects.slice(0, 12).map(effect => ({
    skill: boundedText(effect?.skill, 64), result: oneOf(effect?.result, ['useful', 'neutral', 'harmful', 'unknown']),
    decision_changed: effect?.decision_changed === true, trigger: boundedText(effect?.trigger, 80), prevented_issue: boundedText(effect?.prevented_issue, 120),
  })).filter(effect => effect.skill) : [];
  value.qa_evidence_refs = Array.isArray(receipt.evidence_refs) ? receipt.evidence_refs.slice(0, 20).map(ref => digest(ref)).filter(Boolean) : [];
  // Вердикт testing: явный, иначе только статус самой фазы testing (не BLOCKED/WAITING).
  const verdict = oneOf(receipt.verdict, ['PASS', 'FAIL']);
  if (verdict !== 'unknown') value.qa_verdict = verdict;
  else if (phase === 'testing' && ['PASS', 'FAIL'].includes(status)) value.qa_verdict = status;
  // Harness fingerprint: SHA управляющего слоя, чтобы различие траекторий не приписывалось модели.
  const harness = sha(receipt.harness_sha || receipt.harness?.control_plane_sha);
  if (harness) value.qa_harness_sha = harness;
  // Модели сессии: сырые ID клиента хэшируются тем же алгоритмом, что model.started.
  const models = Array.isArray(receipt.models)
    ? receipt.models.filter(model => typeof model === 'string' && model.trim()).map(model => model.trim().slice(0, 120)) : [];
  if (models.length) value.qa_models = [...new Set(models)].slice(0, 8).map(digest);
  else if (Array.isArray(event.observedModels)) value.qa_models = event.observedModels.filter(id => /^[a-f0-9]{64}$/.test(id)).slice(0, 8);
  // Поштучные findings: только ID, закрытая классификация и severity; текста нет.
  const items = Array.isArray(findings.items) ? findings.items.slice(0, 50).map(item => {
    const id = boundedText(item?.id, 80);
    if (!id || !/^[A-Za-z0-9][A-Za-z0-9._:-]{0,79}$/.test(id)) return null;
    return { id,
      classification: oneOf(item?.classification, ['product_bug', 'observation', 'oracle_gap', 'tool_blocker',
        'test_bug', 'infrastructure', 'automation_drift', 'test_data_limitation', 'testability_gap', 'unknown']),
      severity: oneOf(item?.severity, ['critical', 'major', 'minor', 'trivial', 'unknown']),
      evidence_ref: item?.evidence_ref != null ? digest(item.evidence_ref) : null };
  }).filter(Boolean) : [];
  if (Array.isArray(findings.items)) {
    value.qa_finding_items = items;
    if (new Set(items.map(item => item.id)).size !== findings.items.length) value.qa_findings_incomplete = true;
  }
  if (Number.isFinite(receipt.started_at)) value.qa_started_at = new Date(receipt.started_at).toISOString();
  if (Number.isFinite(receipt.finished_at)) value.qa_finished_at = new Date(receipt.finished_at).toISOString();
}

// Метка oracle-а приходит после вердикта (stage-regression или пользователь).
// Это не самоотчёт оцениваемого агента: источник и цель обязательны.
function normalizeQaOutcome(event, value) {
  const outcome = event.outcome && typeof event.outcome === 'object' ? event.outcome : event;
  const targetKind = oneOf(outcome.target_kind, ['finding', 'verdict', 'tool_error']);
  const label = oneOf(outcome.label, ['CONFIRMED', 'REJECTED', 'UNKNOWN']);
  const oracleKind = oneOf(outcome.oracle_kind, ['stage_regression', 'user_acceptance', 'manual_triage']);
  const targetId = boundedText(outcome.target_id, 96);
  const task = boundedText(outcome.task_id || event.taskId, 12);
  const run = boundedText(outcome.qa_run_id || event.qaRunId, 96);
  if (targetKind === 'unknown' || label === 'unknown' || oracleKind === 'unknown'
    || !targetId || !/^[A-Za-z0-9][A-Za-z0-9._:-]{0,95}$/.test(targetId)
    || !task || !/^[1-9][0-9]{0,11}$/.test(task)
    || !run || !/^[A-Za-z0-9][A-Za-z0-9._:-]{0,95}$/.test(run)
    || (label !== 'UNKNOWN' && outcome.oracle_ref == null)) throw new Error('QA_OUTCOME');
  value.task_id = task; value.qa_run_id = run; value.binding_source = 'explicit_outcome';
  value.qa_target_kind = targetKind; value.qa_target_id = targetId;
  value.qa_label = label; value.qa_oracle_kind = oracleKind;
  value.qa_target_phase = ['context-review', 'testing', 'stage-regression'].includes(outcome.target_phase)
    ? outcome.target_phase : 'testing';
  if (outcome.oracle_ref != null) value.qa_oracle_ref = digest(outcome.oracle_ref);
  if (outcome.reason != null) value.qa_outcome_reason = oneOf(outcome.reason,
    ['reproduced', 'fixed', 'not_reproduced', 'invalid', 'out_of_scope', 'unavailable', 'unknown']);
}

// Компактный снимок траектории при выходе из фазы: сохраняется, когда raw-события
// уже могут быть удалены retention-ом. Это наблюдённые события, не полное покрытие.
const TRAJECTORY_COUNTS = ['events', 'tool_started', 'tool_calls', 'tool_errors', 'tool_unknown', 'retries',
  'batch_queries', 'batch_commands', 'prebind_reads', 'prebind_opaque_calls',
  'opaque_execute', 'opaque_ctx_execute', 'opaque_ctx_batch',
  'rag_search_calls', 'rag_context_calls', 'rag_explore_calls', 'rag_affected_calls',
  'rag_search_completed', 'rag_context_completed', 'rag_explore_completed', 'rag_affected_completed',
  'rag_items', 'rag_chars', 'rag_ms', 'rag_errors', 'rag_empty', 'rag_reused', 'rag_repeats', 'rag_gaps', 'rag_scip',
  'source_reads', 'repeat_reads', 'unversioned_reads', 'opaque_calls', 'source_errors', 'source_ms', 'untimed_reads',
  'model_steps', 'model_failures', 'skill_loads', 'context_reads', 'user_messages', 'permission_events'];
function normalizeTrajectory(input) {
  if (!input || typeof input !== 'object' || Array.isArray(input)) return null;
  const value = { schema_version: 1, semantics: 'observed_events_not_full_client_coverage' };
  for (const key of TRAJECTORY_COUNTS) {
    const count = boundedCount(input[key]);
    if (count !== null) value[key] = count;
  }
  const stamp = item => Number.isSafeInteger(item) && item > 0 && item <= 8640000000000000 ? item : null;
  const first = stamp(input.first_at), last = stamp(input.last_at);
  if (first && last && first <= last) { value.first_at = first; value.last_at = last; value.window_ms = last - first; }
  if (input.truncated === true) value.truncated = true;
  const tokens = input.tokens && typeof input.tokens === 'object'
    ? Object.fromEntries(['input', 'output', 'reasoning', 'cache_read', 'cache_write']
      .map(key => [key, boundedCount(input.tokens[key])]).filter(([, item]) => item !== null)) : {};
  if (Object.keys(tokens).length) { value.tokens = tokens; value.token_semantics = 'separate_fields_overlap_unknown'; }
  return Object.keys(value).length > 2 ? value : null;
}

function errorCategory(error) {
  if (error?.status === 429) return 'rate_limit';
  if ([401, 403].includes(error?.status)) return 'authorization';
  if (error?.status >= 500 && error?.status <= 599) return 'remote_server';
  return ({ ETIMEDOUT: 'timeout', AbortError: 'cancelled', ENOENT: 'not_found',
    ECONNREFUSED: 'connection', ECONNRESET: 'connection' })[error?.code || error?.name] || 'unknown';
}

function normalize(event, config, directory) {
  if (!ordinaryTypes.has(event.type) && !extraTypes.has(event.type)) throw new Error('EVENT_TYPE');
  // Базовые allowlist и псевдонимизация общие с v1; новые поля перечислены явно.
  const value = core.normalize({ ...event, type: ordinaryTypes.has(event.type) ? event.type : 'collector.attached' }, config, 'opencode', directory);
  value.schema_version = 2; value.collector_version = 2; value.event_type = event.type;
  value.location_scope = 'plugin_instance';
  const explicitRecord = event.type === 'qa.receipt' || event.type === 'qa.outcome';
  const binding = explicitRecord ? null : config.sessionBindings?.[value.session_id];
  const eventTime = Number.isFinite(event.occurredAt) ? event.occurredAt : Date.now();
  if (binding?.source === 'explicit_controller' && /^[1-9][0-9]{0,11}$/.test(binding.task_id || '')
    && /^[a-f0-9]{64}$/.test(binding.evidence_ref || '') && Number.isFinite(Date.parse(binding.effective_from))
    && eventTime >= Date.parse(binding.effective_from)) {
    value.task_id = binding.task_id;
    value.phase = ['context-review', 'testing', 'stage-regression', 'analysis', 'implementation', 'verification'].includes(binding.phase) ? binding.phase : null;
    value.binding_source = 'explicit_controller'; value.binding_evidence_ref = binding.evidence_ref;
    if (/^[a-f0-9]{64}$/.test(binding.qa_run_hash || '')) value.qa_run_hash = binding.qa_run_hash;
  }
  if (['qa.phase.entered', 'qa.phase.exited'].includes(event.type)
    && (!value.qa_run_hash || value.qa_run_hash !== event.qaRunHash)) throw new Error('QA_PHASE_BINDING');
  if (/^\d+\.\d+\.\d+(?:[-+][a-zA-Z0-9.-]{1,48})?$/.test(event.clientVersion || '')) value.client_version = event.clientVersion;
  if (Number.isFinite(event.occurredAt) && event.occurredAt > 0 && event.occurredAt <= Date.now()) value.occurred_at = new Date(event.occurredAt).toISOString();
  if (typeof event.toolNameConflict === 'boolean') value.tool_name_conflict = event.toolNameConflict;
  if (event.type === 'tool.finished') value.pair_state = oneOf(event.pairState, ['matched', 'start_missing']);
  if (event.type === 'tool.finished' && event.tool === 'ctx_batch'
      && boundedCount(event.batchQueries) !== null && boundedCount(event.batchCommands) !== null) {
    value.batch_queries = event.batchQueries;
    value.batch_commands = event.batchCommands;
  }
  if (event.type === 'skill.loaded' && !value.skill) value.skill_gap = event.skill ? 'not_in_registry' : 'name_unavailable';
  // Имена промптов и навыков только из реестров; сам путь и содержимое не сохраняются.
  if (Array.isArray(config.prompts) && config.prompts.includes(event.promptRef)) value.prompt_ref = event.promptRef;
  if (config.skills.includes(event.skillRef)) value.skill_ref = event.skillRef;
  if (event.type === 'session.context') {
    // Задача из ветки сессии: только номер из allowlist-шаблона, не имя ветки.
    const branchTask = /^[1-9][0-9]{0,11}$/.test(event.taskId || '') ? event.taskId : null;
    value.task_source = event.taskSource === 'branch_derived' && !branchTask ? 'unknown'
      : oneOf(event.taskSource, ['branch_derived', 'no_task_branch', 'unavailable']);
    if (event.taskSource === 'branch_derived' && branchTask && !value.task_id) {
      value.task_id = branchTask; value.binding_source = 'branch_derived';
    }
    // Имя сессии из SDK (метаданные TUI), по явному запросу пользователя на сопоставление.
    if (typeof event.sessionTitle === 'string' && event.sessionTitle.trim()) {
      value.session_title = event.sessionTitle.trim().slice(0, 200);
    }
  }
  if (event.type === 'qa.receipt') normalizeQaReceipt(event, value);
  if (event.type === 'qa.outcome') normalizeQaOutcome(event, value);
  if (explicitRecord) value.qa_run_hash = digest(value.qa_run_id);
  if (event.type === 'qa.phase.entered' && event.fromLauncher === true) value.qa_late_start = true;
  if (event.type === 'qa.phase.exited') {
    const trajectory = normalizeTrajectory(event.trajectory);
    if (trajectory) value.qa_trajectory = trajectory;
  }
  if (event.type === 'context.read' && !value.task_id && /^[1-9][0-9]{0,11}$/.test(event.taskCandidate || '')) {
    // Fallback: задача угадана по allowlist-шаблону пути, ниже явного bind и ветки.
    value.task_id = event.taskCandidate; value.binding_source = 'path_derived';
  }
  if (event.type === 'context.read') {
    // Кэш before уже удалил путь; сохраняем прежнюю идентичность SHA256(path), без двойного хэша.
    if (/^[a-f0-9]{64}$/.test(event.sourceDigest || '')) value.source_id = event.sourceDigest;
    value.version_state = value.context_version ? 'observed' : 'unavailable';
    if (value.context_version && event.versionScope === 'returned_text') value.version_scope = 'returned_text';
    value.range_state = value.offset !== undefined || value.limit !== undefined ? 'requested' : 'unavailable';
  }
  if (event.errorCategory != null) value.error_category = oneOf(event.errorCategory,
    ['rate_limit', 'authorization', 'remote_server', 'timeout', 'cancelled', 'not_found', 'connection']);
  if (event.type.startsWith('usage.') || ['model.finished', 'model.failed'].includes(event.type)) {
    value.usage_kind = event.type === 'usage.snapshot' ? 'session_cumulative' : event.type.startsWith('model.') ? 'step_not_added_to_snapshot' : 'auxiliary';
    value.cost_source = 'client_reported_not_invoice';
    value.cost_usd = nonnegative(event.cost);
    value.token_semantics = 'separate_fields_overlap_unknown';
    value.tokens = Object.fromEntries(['input', 'output', 'reasoning'].map(k => [k, nonnegative(event.tokens?.[k])]));
    value.tokens.cache_read = nonnegative(event.tokens?.cache?.read);
    value.tokens.cache_write = nonnegative(event.tokens?.cache?.write);
    if (event.model?.id) value.model_id = digest(event.model.id);
    if (event.model?.providerID) value.provider_id = digest(event.model.providerID);
    if (event.type === 'usage.auxiliary') value.usage_source = oneOf(event.usageSource, ['title', 'compaction']);
  }
  if (event.messageID != null) value.message_id = digest(event.messageID);
  // Атрибуция модели для шага или tool-события; сырой ID не сохраняется.
  if (typeof event.modelID === 'string' && event.modelID) value.model_id = digest(event.modelID);
  if (Number.isSafeInteger(event.startedAt) && event.startedAt > 0 && event.startedAt <= Date.now()) value.started_at = event.startedAt;
  if (event.type === 'model.started' && event.model) {
    if (typeof event.model.id === 'string') value.model_id = digest(event.model.id);
    if (typeof event.model.providerID === 'string') value.provider_id = digest(event.model.providerID);
  }
  if (['compaction.started', 'session.compacted', 'compaction.failed'].includes(event.type)) value.compaction_reason = oneOf(event.compactionReason, ['auto', 'manual']);
  if (Number.isSafeInteger(event.attempt) && event.attempt > 0) value.attempt = event.attempt;
  if (Number.isSafeInteger(event.retryAt) && event.retryAt >= 0) value.retry_at = event.retryAt;
  if (event.requestID != null) value.request_id = digest(event.requestID);
  if (['permission.asked', 'permission.evaluated'].includes(event.type)) {
    value.action_category = oneOf(event.action, ['shell', 'read', 'edit', 'external_directory', 'webfetch', 'websearch', 'task']);
    value.decision_scope = 'request_not_final_decision';
    // Ресурсы могут содержать секреты/команды: не сохраняем даже их хэш.
  }
  if (event.type === 'permission.evaluated') {
    value.observed_effect = oneOf(event.effect, ['allow', 'ask']);
    value.decision_scope = 'hook_snapshot_not_final_decision';
  }
  if (event.type === 'permission.replied') {
    value.reply = oneOf(event.reply, ['once', 'always', 'reject']);
    value.decision_scope = 'user_reply_not_final_decision';
  }
  if (event.type === 'collector.degraded') value.reason = oneOf(event.reason,
    ['subscription_failed', 'registration_failed', 'unsupported_event_shape']);
  return value;
}

function failureReason(error) {
  if (/busy|locked/i.test(error?.message || '')) return 'SQLITE_BUSY';
  return ['CONFIG_VERSION', 'STORAGE_LIMIT', 'EVENT_SIZE', 'SCHEMA_VERSION', 'UNSAFE_STORAGE', 'EVENT_TYPE'].includes(error?.message)
    ? error.message : 'COLLECTION_FAILED';
}

// Реестр имён промптов из репозитория location: agents/*/prompts/*.md и QA-LAUNCH.md.
// Ошибка чтения не мешает сбору; вне репозитория реестр пуст и имена не сохраняются.
function promptRegistry(directory) {
  try {
    const names = [];
    for (const contract of fs.readdirSync(path.join(directory, 'agents'), { withFileTypes: true })) {
      if (!contract.isDirectory()) continue;
      let items;
      try { items = fs.readdirSync(path.join(directory, 'agents', contract.name, 'prompts'), { withFileTypes: true }); } catch { continue; }
      for (const item of items) if (item.isFile() && /^[a-z0-9-]{1,64}\.md$/.test(item.name)) names.push(item.name.slice(0, -3));
    }
    if (fs.existsSync(path.join(directory, 'QA-LAUNCH.md'))) names.push('QA-LAUNCH');
    return [...new Set(names)];
  } catch { return []; }
}

function createCollector({ directory, stateDir = core.DEFAULT_STATE, maintainStorage = true } = {}) {
  let db, config;
  const filename = path.join(stateDir, 'events.sqlite3');
  const health = { status: 'INITIALIZING', inserted: 0, duplicates: 0, failed: 0, last_inserted_at: null, reason: null };
  const inert = () => ({ enabled: false, health: () => ({ ...health }), record: () => health.status, close() {} });
  const markFailure = error => {
    health.status = 'DEGRADED'; health.failed++; health.reason = failureReason(error);
    try {
      // Сначала проверяем владельца/права каталога; при повреждённой конфигурации ничего не пишем.
      core.settings(stateDir);
      fs.writeFileSync(path.join(stateDir, 'opencode-next-incomplete.json'), JSON.stringify({
        incomplete: true, reason: health.reason, exact_loss_count: 'unknown', observed_at: new Date().toISOString(),
      }) + '\n', { flag: 'wx', mode: 0o600 });
    } catch {}
  };
  try { config = core.settings(stateDir); } catch { health.status = 'CONFIG_ERROR'; health.reason = 'CONFIG_UNAVAILABLE'; return inert(); }
  if (config.enabled !== true) { health.status = 'DISABLED'; return inert(); }
  // Обслуживание отдельно от record(): ограниченный пакет при старте и раз в сутки.
  if (maintainStorage) core.maintain(stateDir);
  const prompts = promptRegistry(directory);
  try {
    const stat = fs.lstatSync(filename);
    if (!stat.isFile() || stat.isSymbolicLink() || (stat.mode & 0o077) || (process.getuid && stat.uid !== process.getuid())) throw new Error('UNSAFE_STORAGE');
    db = core.database(filename);
    db.exec(`PRAGMA busy_timeout=0; PRAGMA wal_autocheckpoint=128; PRAGMA max_page_count=${core.LIMITS.maxPages}`);
    if (db.prepare('PRAGMA user_version').get().user_version !== 1) throw new Error('SCHEMA_VERSION');
  } catch (error) { try { db?.close(); } catch {} markFailure(error); return inert(); }
  health.status = 'READY';
  const maintenance = maintainStorage ? setInterval(() => core.maintain(stateDir), 86400000) : null;
  maintenance?.unref();
  return {
    enabled: true,
    health: () => ({ ...health }),
    record(event) {
      let transaction = false;
      try {
        const current = core.settings(stateDir);
        if (current.enabled !== true) { health.status = 'DISABLED'; return 'DISABLED'; }
        const value = normalize(event, { ...current, prompts }, directory);
        const payload = JSON.stringify(value);
        if (Buffer.byteLength(payload) > core.LIMITS.eventBytes) throw new Error('EVENT_SIZE');
        const key = event.sourceID != null || (event.callID != null && event.sessionID != null)
          ? digest(`opencode|${value.session_id}|${value.call_id}|${value.source_id}|${event.type}|${value.skill || ''}|${JSON.stringify(value.skills || [])}`)
          : crypto.randomUUID();
        db.exec('BEGIN IMMEDIATE'); transaction = true;
        const bytes = [filename, `${filename}-wal`].reduce((n, file) => n + (fs.existsSync(file) ? fs.statSync(file).size : 0), 0);
        if (bytes + 65536 > core.LIMITS.maxBytes) throw new Error('STORAGE_LIMIT');
        const now = new Date().toISOString();
        if (value.session_id) db.prepare('INSERT OR IGNORE INTO sessions VALUES (?, ?, ?)').run(value.session_id, 'opencode', now);
        const inserted = Number(db.prepare('INSERT OR IGNORE INTO events VALUES (?, ?, ?, ?, ?, ?)').run(key, now, event.type, value.session_id, 'opencode', payload).changes) === 1;
        if (inserted) db.prepare('INSERT INTO collector_health VALUES (?, ?) ON CONFLICT(client) DO UPDATE SET last_written=excluded.last_written').run('opencode', now);
        db.exec('COMMIT'); transaction = false;
        health.status = health.failed ? 'RECOVERED_WITH_GAPS' : 'READY';
        if (inserted) { health.inserted++; health.last_inserted_at = now; } else health.duplicates++;
        return inserted ? 'INSERTED' : 'DUPLICATE';
      } catch (error) {
        if (transaction) try { db.exec('ROLLBACK'); } catch {}
        markFailure(error); return 'FAILED';
      }
    },
    close() { clearInterval(maintenance); try { db.close(); } catch {} },
  };
}

module.exports = { normalize, errorCategory, createCollector };
