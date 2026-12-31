// Пассивный native V2 adapter; активное подключение — .opencode/plugins/agent-telemetry.js.
import telemetry from './agent-telemetry-next.cjs';
import { createHash } from 'node:crypto';
import { execFile } from 'node:child_process';

// Только уже возвращённый текст; не перечитываем файл и не храним output.
function returnedVersion(result) {
  const chunks = typeof result === 'string' ? [result] : typeof result?.content === 'string' ? [result.content]
    : typeof result?.output === 'string' ? [result.output]
    : Array.isArray(result?.content) && result.content.length <= 128 && result.content.every(p => p.type === 'text' && typeof p.text === 'string')
      ? result.content.map(p => p.text) : null;
  if (!chunks || chunks.some(text => text.length > 65536)
    || chunks.reduce((n, text) => n + Buffer.byteLength(text), 0) > 65536) return undefined;
  const hash = createHash('sha256');
  for (const text of chunks) hash.update(String(Buffer.byteLength(text))).update(':').update(text);
  return hash.digest('hex');
}

const eventTypes = ['session.compaction.started', 'session.compaction.ended', 'session.compaction.failed',
  'session.retry.scheduled', 'session.usage.updated', 'permission.asked', 'permission.replied',
  'session.step.started', 'session.step.streamed', 'session.step.ended', 'session.step.failed'];

// Из пути read-инструмента остаются только имена допустимой формы; путь не хранится.
// Валидацию по реестрам выполняет collector: неизвестные имена отбрасываются.
function sourceIdentity(source) {
  if (typeof source !== 'string') return {};
  let match = /(?:^|\/)skills\/([a-z0-9-]{1,64})\/SKILL\.md$/.exec(source);
  if (match) return { skillRef: match[1] };
  match = /(?:^|\/)agents\/[a-z0-9-]+\/prompts\/([a-z0-9-]{1,64})\.md$/.exec(source);
  if (match) return { promptRef: match[1] };
  if (/(?:^|\/)QA-LAUNCH\.md$/.test(source)) return { promptRef: 'QA-LAUNCH' };
  return {};
}

// Fallback-кандидат задачи по шаблонам веток и worktree: qa-<номер>, slider-autotests-<номер>.
function taskCandidate(source) {
  if (typeof source !== 'string') return null;
  const match = /(?:^|\/)(?:qa-(\d{1,12})|slider-autotests-(\d{1,12}))(?:$|[/.])/.exec(source);
  const digits = match ? (match[1] || match[2]).replace(/^0+(?=\d)/, '') : null;
  return digits || null;
}

export default {
  id: 'slider.agent-telemetry.next',
  async setup(context) {
    const collector = telemetry.createCollector({ directory: context.location.directory });
    if (!collector.enabled) return;
    const registrations = [], started = new Map(), controller = new AbortController();
    const common = { clientVersion: context.app?.version };
    const record = event => collector.record({ ...common, ...event });
    const key = event => typeof event.sessionID === 'string' && typeof event.id === 'string' ? JSON.stringify([event.sessionID, event.id]) : null;
    // Задача сессии по ветке: одна попытка на сессию, найденное задача блокирует path-fallback.
    const branchTask = new Map();
    // Последняя наблюдённая модель сессии: атрибуция tool-событий и завершения шага.
    const modelBySession = new Map();
    const recordTask = (sessionID, taskSource, sessionTitle) =>
      record({ type: 'session.context', sessionID, sourceID: `context:${sessionID}`, taskSource, sessionTitle });
    // Имя сессии меняется в TUI после старта: обновляем на каждом 5-м промпте.
    const promptCounts = new Map();
    const refreshTitle = async sessionID => {
      try {
        if (controller.signal.aborted) return;
        const client = context.client;
        if (typeof client?.session?.get !== 'function') return;
        const data = await client.session.get({ sessionID });
        const rawTitle = data?.title ?? data?.data?.title;
        const sessionTitle = typeof rawTitle === 'string' && rawTitle.trim() ? rawTitle.trim().slice(0, 200) : undefined;
        if (sessionTitle) record({ type: 'session.context', sessionID, taskSource: 'no_task_branch', sessionTitle });
      } catch { /* имя сессии не критично для сбора */ }
    };
    const discoverTask = async sessionID => {
      if (branchTask.has(sessionID)) return;
      branchTask.set(sessionID, null);
      try {
        if (controller.signal.aborted) return;
        const client = context.client;
        if (typeof client?.session?.get !== 'function') return recordTask(sessionID, 'unavailable');
        const data = await client.session.get({ sessionID });
        const rawTitle = data?.title ?? data?.data?.title;
        const sessionTitle = typeof rawTitle === 'string' && rawTitle.trim() ? rawTitle.trim().slice(0, 200) : undefined;
        // V2.2.7: directory живёт в location сессии (data.location.directory).
        const directory = data?.location?.directory ?? data?.data?.location?.directory;
        if (typeof directory !== 'string' || directory.length === 0 || directory.length > 4096) {
          return recordTask(sessionID, 'unavailable', sessionTitle);
        }
        if (controller.signal.aborted) return;
        execFile('git', ['-C', directory, 'branch', '--show-current'], { timeout: 3000 }, (error, stdout) => {
          if (controller.signal.aborted) return;
          const branch = error ? '' : String(stdout).trim();
          const match = /(?:^|\/)qa-(\d{1,12})$/.exec(branch);
          if (!match) return recordTask(sessionID, branch ? 'no_task_branch' : 'unavailable', sessionTitle);
          const task = match[1].replace(/^0+(?=\d)/, '');
          branchTask.set(sessionID, task);
          record({ type: 'session.context', sessionID, sourceID: `context:${sessionID}`, taskSource: 'branch_derived', taskId: task, sessionTitle });
        });
      } catch {
        if (!controller.signal.aborted) recordTask(sessionID, 'unavailable');
      }
    };
    const dispose = async () => {
      controller.abort();
      for (const registration of registrations) await registration.dispose();
      started.clear(); branchTask.clear(); modelBySession.clear(); promptCounts.clear(); collector.close();
    };
    try {
      registrations.push(await context.session.hook('prompt', event => {
        record({ type: 'user.message', sessionID: event.sessionID, sourceID: event.messageID });
        // Асинхронно и не в потоке промпта: git и SDK-вызов не замедляют ответ.
        void discoverTask(event.sessionID);
        const count = (promptCounts.get(event.sessionID) || 0) + 1;
        promptCounts.set(event.sessionID, count);
        if (count % 5 === 0) void refreshTitle(event.sessionID);
      }));
      registrations.push(await context.tool.hook('execute.before', event => {
        const id = key(event);
        if (id !== null && !started.has(id)) {
          if (started.size >= 4096) started.delete(started.keys().next().value);
          // Кэш не хранит команду, результат, путь или текст; источник сразу псевдонимизируется.
          const source = event.input?.path || event.input?.filePath || event.input?.file;
          const isRead = ['read', 'read_file', 'read_ex'].includes(event.tool);
          const lookup = ['grep', 'glob', 'webfetch', 'websearch', 'ctx_search', 'ctx_index', 'ctx_resume'].includes(event.tool)
            || (event.tool === 'ctx_execute' && !!event.input?.file);
          const task = isRead ? taskCandidate(source) : null;
          started.set(id, { time: performance.now(), tool: event.tool,
            batch: event.tool === 'ctx_batch' && Array.isArray(event.input?.queries)
              && Array.isArray(event.input?.commands)
              ? { batchQueries: event.input.queries.length, batchCommands: event.input.commands.length } : undefined,
            lookup: lookup ? createHash('sha256').update(JSON.stringify([event.tool, event.input])).digest('hex') : undefined,
            read: isRead ? {
              sourceDigest: typeof source === 'string' ? createHash('sha256').update(source).digest('hex') : undefined,
              offset: event.input?.offset, limit: event.input?.limit,
              ...sourceIdentity(source),
              ...(task && branchTask.get(event.sessionID) == null ? { taskCandidate: task } : {}),
            } : undefined,
            skill: event.tool === 'skill' ? event.input?.name || event.input?.id : undefined });
        }
        record({ type: 'tool.started', sessionID: event.sessionID, callID: event.id, tool: event.tool,
          modelID: modelBySession.get(event.sessionID) });
      }));
      registrations.push(await context.tool.hook('execute.after', event => {
        const id = key(event), start = started.get(id); started.delete(id);
        const base = { sessionID: event.sessionID, callID: event.id, tool: start?.tool || event.tool,
          modelID: modelBySession.get(event.sessionID) };
        record({ ...base, ...start?.batch, type: 'tool.finished', status: event.status,
          pairState: start ? 'matched' : 'start_missing', toolNameConflict: !!start && start.tool !== event.tool,
          durationMs: start ? performance.now() - start.time : undefined, durationSource: 'observer_hook_interval',
          errorCategory: event.status === 'error' ? telemetry.errorCategory(event.error) : undefined });
        if (base.tool === 'skill' && event.status === 'completed') record({ ...base, type: 'skill.loaded', skill: start?.skill || event.input?.name || event.input?.id });
        if (start?.lookup || (['read', 'read_file', 'read_ex'].includes(base.tool) && event.status === 'completed')) {
          // Версия видимого текстового фрагмента, НЕ всего файла. Диапазон остаётся запрошенным.
          const version = returnedVersion(event.result);
          record({ ...base, type: 'context.read', ...start?.read, version, status: event.status,
            ...(start?.lookup ? { sourceDigest: start.lookup } : {}),
            versionScope: version ? 'returned_text' : undefined });
        }
      }));
      if (context.permission?.hook) {
        registrations.push(await context.permission.hook('evaluate', event => {
          // Это промежуточное значение hook, не окончательное разрешение. Ничего не меняем.
          record({ type: 'permission.evaluated', sessionID: event.sessionID,
            action: event.action, effect: event.effect });
        }));
      }
      if (context.event?.subscribe) {
        void (async () => {
          try {
            for await (const event of context.event.subscribe({ types: eventTypes, signal: controller.signal })) {
              if (controller.signal.aborted) break;
              const d = event.data;
              if (!d || typeof event.id !== 'string' || typeof d.sessionID !== 'string') continue;
              const base = { sessionID: d.sessionID, sourceID: event.id, occurredAt: event.created };
              const type = { 'session.compaction.started': 'compaction.started', 'session.compaction.ended': 'session.compacted',
                'session.compaction.failed': 'compaction.failed', 'session.retry.scheduled': 'retry.scheduled',
                'session.usage.updated': 'usage.snapshot',
                 'permission.asked': 'permission.asked', 'permission.replied': 'permission.replied',
                 'session.step.started': 'model.started', 'session.step.streamed': 'model.streamed',
                 'session.step.ended': 'model.finished', 'session.step.failed': 'model.failed' }[event.type];
              if (!type) continue;
              if (type === 'model.started' && d.model?.id) modelBySession.set(d.sessionID, d.model.id);
              const modelID = type.startsWith('model.') ? (d.model?.id ?? modelBySession.get(d.sessionID)) : undefined;
               record({ ...base, type, tokens: d.tokens, cost: d.cost, usageSource: d.source, model: d.model,
                 ...(modelID ? { modelID } : {}),
                 messageID: d.assistantMessageID, startedAt: d.started, compactionReason: d.reason,
                errorCategory: d.error ? telemetry.errorCategory(d.error) : undefined,
                attempt: d.attempt, retryAt: d.at, requestID: d.requestID || d.id, action: d.action, reply: d.reply });
            }
          } catch {
            if (!controller.signal.aborted) record({ type: 'collector.degraded', reason: 'subscription_failed' });
          }
        })();
      }
      record({ type: 'collector.attached' });
    } catch {
      record({ type: 'collector.degraded', reason: 'registration_failed' });
      await dispose(); return;
    }
    return dispose;
  },
};
