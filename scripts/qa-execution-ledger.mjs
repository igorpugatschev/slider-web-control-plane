#!/usr/bin/env node
// Журнал исполнения: завершение команды требует ревью, но не меняет QA-verdict.
import fs from 'node:fs';
import path from 'node:path';
import {createHash, randomUUID} from 'node:crypto';
import {spawn, spawnSync} from 'node:child_process';
import {fileURLToPath} from 'node:url';

const hash = bytes => createHash('sha256').update(bytes).digest('hex');
function id(value) {
  if (typeof value !== 'string' || !/^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,159}$/.test(value)) throw new Error('Некорректный ID');
  return value;
}
function location(root, task, run) {
  const base = path.resolve(root);
  for (let parent = path.dirname(base); parent !== path.dirname(parent); parent = path.dirname(parent)) {
    if (fs.existsSync(parent) && fs.lstatSync(parent).isSymbolicLink() && !['/tmp', '/var'].includes(parent)) throw new Error('Symlink ancestor ledger запрещён');
  }
  const parts = [base, path.join(base, id(task)), path.join(base, id(task), id(run))];
  for (const part of parts) if (fs.existsSync(part) && fs.lstatSync(part).isSymbolicLink()) throw new Error('Symlink в ledger запрещён');
  return parts.at(-1);
}
const read = file => {
  if (fs.lstatSync(file).isSymbolicLink()) throw new Error('Symlink receipt запрещён');
  return JSON.parse(fs.readFileSync(file, 'utf8'));
};
function receipt(file) {
  const absolute = path.resolve(file);
  return {path: absolute, sha256: hash(fs.readFileSync(absolute))};
}
function immutable(file, data) {
  fs.writeFileSync(file, JSON.stringify(data, null, 2) + '\n', {flag: 'wx', mode: 0o600});
}
export function initRun(root, manifest, runId = randomUUID()) {
  const {task_id, case_id, deployment_ref, source_files} = manifest;
  id(task_id); id(case_id); id(runId);
  if (typeof deployment_ref !== 'string' || !deployment_ref.trim()) throw new Error('Нужен deployment_ref, включая явный UNKNOWN');
  if (!Array.isArray(source_files) || !source_files.length) throw new Error('Нужны исходники проверки');
  const sources = source_files.map(receipt);
  const signature = hash(JSON.stringify({case_id, deployment_ref, sources}));
  const dir = location(root, task_id, runId);
  fs.mkdirSync(dir, {recursive: true, mode: 0o700});
  immutable(path.join(dir, 'start.json'), {
    schema_version: 1, task_id, case_id, run_id: runId,
    deployment_ref, sources, signature,
    session_id: manifest.session_id ?? null,
    started_at: new Date().toISOString(),
    repeat_reason: manifest.repeat_reason ?? null,
    provenance: manifest.provenance ?? 'COMMAND_START',
  });
  return {run_id: runId, directory: dir};
}
export function finishRun(root, task, run, result) {
  const dir = location(root, task, run);
  read(path.join(dir, 'start.json'));
  if (result.exit_code !== null && !Number.isInteger(result.exit_code)) throw new Error('Нужен фактический exit_code или null при прерывании');
  if (result.exit_code === null && !result.signal && !result.error && !result.handoff) throw new Error('Нет terminal evidence');
  immutable(path.join(dir, 'terminal.json'), {
    task_id: task, run_id: run, status: 'REVIEW_DUE',
    start: receipt(path.join(dir, 'start.json')),
    exit_code: result.exit_code, signal: result.signal ?? null,
    error: result.error ?? null, handoff: result.handoff ?? null, log: receipt(result.log_path),
    finished_at: new Date().toISOString(),
  });
}
export function reviewRun(root, task, run, review) {
  const dir = location(root, task, run);
  const terminal = read(path.join(dir, 'terminal.json'));
  const nextAction = review.next_action ?? 'REVIEW_ONLY';
  if (!['CONTINUE_AUTHORIZED', 'WAIT_USER', 'TASK_COMPLETE', 'REVIEW_ONLY'].includes(nextAction)) throw new Error('Неизвестное следующее действие');
  if (['CONTINUE_AUTHORIZED', 'WAIT_USER'].includes(nextAction) && !review.next_ref?.trim()) throw new Error('Нужна ссылка на следующее действие/ожидание');
  if (review.decision === 'CHANGES_REQUIRED' && nextAction === 'TASK_COMPLETE') throw new Error('Замечания не означают завершение задачи');
  if (!['ACCEPTED', 'CHANGES_REQUIRED'].includes(review.decision)) throw new Error('Неизвестное решение ревью');
  if (receipt(terminal.start.path).sha256 !== terminal.start.sha256) throw new Error('Manifest изменён после terminal receipt');
  if (receipt(terminal.log.path).sha256 !== terminal.log.sha256) throw new Error('Лог изменён после terminal receipt');
  immutable(path.join(dir, 'review.json'), {
    task_id: task, run_id: run, decision: review.decision,
    next_action: nextAction, next_ref: review.next_ref ?? null,
    start: receipt(path.join(dir, 'start.json')), terminal: receipt(path.join(dir, 'terminal.json')),
    evidence: receipt(review.evidence_path), reviewed_at: new Date().toISOString(),
  });
}
export function ledgerStatus(root, task) {
  const base = path.join(path.resolve(root), id(task));
  if (!fs.existsSync(base)) return [];
  return fs.readdirSync(base).sort().filter(run => fs.existsSync(path.join(base, run, 'start.json'))).map(run => {
    const dir = location(root, task, run), start = read(path.join(dir, 'start.json'));
    const terminalPath = path.join(dir, 'terminal.json'), reviewPath = path.join(dir, 'review.json');
    const terminal = fs.existsSync(terminalPath) ? read(terminalPath) : null;
    const review = fs.existsSync(reviewPath) ? read(reviewPath) : null;
    const changed = item => {try {return receipt(item.path).sha256 !== item.sha256;} catch {return true;}};
    const integrity = (terminal && [terminal.start, terminal.log].some(changed)) || (review && [review.start, review.terminal, review.evidence].some(changed)) ? 'EVIDENCE_CHANGED' : null;
    return {...start, status: integrity ?? review?.decision ?? (terminal ? 'REVIEW_DUE' : 'RUNNING_OR_INTERRUPTED'), terminal, review};
  });
}
export function taskStatus(rows) {
  if (!rows.length) return {status: 'NOT_OBSERVED', exit_code: 4};
  for (const [status, exit_code] of [['EVIDENCE_CHANGED', 3], ['REVIEW_DUE', 3], ['RUNNING_OR_INTERRUPTED', 4]]) {
    if (rows.some(row => row.status === status)) return {status, exit_code};
  }
  const latest = new Map();
  for (const row of [...rows].sort((a, b) => a.started_at.localeCompare(b.started_at))) latest.set(row.case_id, row);
  const active = [...latest.values()];
  if (active.some(last => rows.filter(row => row.case_id === last.case_id && row.started_at === last.started_at).length > 1)) return {status: 'ORDER_UNKNOWN', exit_code: 6};
  if (active.some(row => row.status === 'CHANGES_REQUIRED')) return {status: 'CHANGES_REQUIRED', exit_code: 6};
  if (active.some(row => row.review?.next_action === 'CONTINUE_AUTHORIZED')) return {status: 'CONTINUE_REQUIRED', exit_code: 6};
  if (active.some(row => row.review?.next_action === 'WAIT_USER')) return {status: 'WAIT_USER', exit_code: 5};
  if (active.some(row => row.review?.next_action !== 'TASK_COMPLETE')) return {status: 'CONTROLLER_ACTION_REQUIRED', exit_code: 6};
  return {status: 'REVIEW_COMPLETE', exit_code: 0};
}

export async function collectExecutorMessages(binding, fetchPage, {maxPages = 10, budgetMs = 20_000} = {}) {
  const messages = new Map(), cursors = new Set();
  const deadline = Date.now() + budgetMs;
  let cursor = null, pages = 0;
  while (pages < maxPages && Date.now() < deadline) {
    const response = await fetchPage(cursor, Math.max(1, deadline - Date.now()));
    pages++;
    for (const message of response.data ?? []) if (!messages.has(message.id)) messages.set(message.id, message);
    if (messages.has(binding.anchor_message_id)) break;
    const next = response.cursor?.next;
    if (!next || cursors.has(next)) break;
    cursors.add(next); cursor = next;
  }
  return {messages: [...messages.values()], pages, anchor_found: messages.has(binding.anchor_message_id)};
}

export function observedRunStatus(rows, runId) {
  const row = rows.find(item => item.run_id === runId);
  if (!row) return {status: 'NOT_OBSERVED', exit_code: 4};
  const summary = taskStatus([row]);
  return {...summary, review_status: row.status};
}

// Session ID сам по себе не задаёт задачу: якорь — последнее поручение Controller.
export function executorObservation(binding, messages, fetchedSessionId = null) {
  if (!binding.session_id || !binding.anchor_message_id) throw new Error('Нужна явная привязка session + anchor');
  const sorted = [...messages].sort((a, b) => (a.time?.created ?? 0) - (b.time?.created ?? 0));
  const index = sorted.findIndex(m => m.id === binding.anchor_message_id && m.type === 'user');
  if (index < 0) return {status: 'SCOPE_UNKNOWN', reason: 'якорь отсутствует в странице; нужна пагинация'};
  const scoped = sorted.slice(index);
  if (scoped.some(m => ['user', 'assistant'].includes(m.type) && !m.sessionID) && fetchedSessionId !== binding.session_id) return {status: 'SCOPE_UNKNOWN', reason: 'нет session identity или доверенной API привязки'};
  if (scoped.some(m => m.sessionID && m.sessionID !== binding.session_id)) return {status: 'SCOPE_UNKNOWN', reason: 'другая сессия'};
  if (scoped.slice(1).some(m => m.type === 'user')) return {status: 'SCOPE_UNKNOWN', reason: 'новое поручение требует явной перепривязки'};
  const assistant = scoped.filter(m => m.type === 'assistant').at(-1);
  if (!assistant || !assistant.time?.completed || !['stop', 'end-turn'].includes(assistant.finish)) return {status: 'RUNNING_OR_UNKNOWN'};
  return {status: 'REVIEW_DUE', session_id: binding.session_id, message_id: assistant.id, completed_at: assistant.time.completed};
}
async function main(args) {
  const command = args.shift();
  const split = args.indexOf('--');
  const child = split < 0 ? [] : args.splice(split).slice(1);
  const opts = {};
  while (args.length) {
    const key = args.shift();
    if (!key?.startsWith('--') || !args.length) throw new Error('Ожидается --ключ значение');
    opts[key.slice(2)] = args.shift();
  }
  if (!opts.ledger) throw new Error('Нужен --ledger');
  if (command === 'status') {
    const rows = ledgerStatus(opts.ledger, opts.task);
    const summary = taskStatus(rows);
    console.log(JSON.stringify({...summary, runs: rows}, null, 2));
    process.exitCode = summary.exit_code;
    return;
  }
  if (command === 'review') {
    reviewRun(opts.ledger, opts.task, opts.run, {decision: opts.decision, evidence_path: opts.evidence, next_action: opts.next, next_ref: opts['next-ref']});
    return;
  }
  const manifest = read(opts.manifest);
  if (command === 'observe' || command === 'watch') {
    // Только чтение API; никаких prompt, смен модели, деплоя или verdict.
    const deadline = Date.now() + (command === 'watch' ? 55_000 : 0);
    do {
      const page = await collectExecutorMessages(manifest, (cursor, remaining) => {
        const params = ['api', 'session.message.list', '--param', `sessionID=${manifest.session_id}`, '--param', 'limit=200'];
        params.push('--param', cursor ? `cursor=${cursor}` : 'order=desc');
        const reply = spawnSync('opencode', params, {encoding: 'utf8', timeout: Math.min(20_000, remaining), maxBuffer: 16 * 1024 * 1024});
        if (reply.status !== 0) throw new Error('OPENCODE_OBSERVATION_UNAVAILABLE');
        return JSON.parse(reply.stdout);
      }, {budgetMs: command === 'watch' ? Math.max(1, Math.min(20_000, deadline - Date.now())) : 20_000});
      const observation = executorObservation(manifest, page.messages, manifest.session_id);
      if (observation.status !== 'RUNNING_OR_UNKNOWN') {
        if (observation.status === 'REVIEW_DUE') {
          const runId = 'handoff-' + id(observation.message_id);
          const dir = location(opts.ledger, manifest.task_id, runId);
          if (!fs.existsSync(path.join(dir, 'terminal.json'))) {
            if (!fs.existsSync(path.join(dir, 'start.json'))) initRun(opts.ledger, {...manifest, provenance: 'HANDOFF_OBSERVATION_ONLY'}, runId);
            const file = path.join(dir, 'observation.json');
            if (!fs.existsSync(file)) immutable(file, observation);
            finishRun(opts.ledger, manifest.task_id, runId, {exit_code: null, handoff: observation, log_path: file});
          }
        }
        const state = observation.status === 'REVIEW_DUE'
          ? observedRunStatus(ledgerStatus(opts.ledger, manifest.task_id), 'handoff-' + observation.message_id)
          : {status: observation.status, exit_code: 4};
        console.log(JSON.stringify({task_id: manifest.task_id, observation, ...state, pages: page.pages}));
        process.exitCode = state.exit_code;
        return;
      }
      console.log(JSON.stringify({task_id: manifest.task_id, ...observation, pages: page.pages}));
      process.exitCode = 4;
      if (Date.now() >= deadline) return;
      await new Promise(resolve => setTimeout(resolve, Math.min(10_000, deadline - Date.now())));
    } while (Date.now() < deadline);
    return;
  }
  if (command !== 'run' || !child.length) throw new Error('Команды: run/observe/watch/status/review');
  const existing = ledgerStatus(opts.ledger, manifest.task_id).filter(r => r.case_id === manifest.case_id);
  if (existing.length && !manifest.repeat_reason?.trim()) throw new Error('Повтор требует repeat_reason: причина, изменение, различающий результат');
  const run = initRun(opts.ledger, manifest);
  console.log(JSON.stringify({task_id: manifest.task_id, ...run}));
  const log = path.join(run.directory, 'output.log');
  const fd = fs.openSync(log, 'wx', 0o600);
  // Команда не сохраняется: argv/env могут содержать секреты. Raw log локален.
  const processChild = spawn(child[0], child.slice(1), {cwd: opts.cwd ?? process.cwd(), shell: false, stdio: ['ignore', fd, fd]});
  let launchError = null;
  processChild.on('error', e => { launchError = e.code ?? 'SPAWN_ERROR'; });
  for (const signal of ['SIGINT', 'SIGTERM']) process.once(signal, () => processChild.kill(signal));
  await new Promise(resolve => processChild.on('close', (code, signal) => {
    fs.closeSync(fd);
    finishRun(opts.ledger, manifest.task_id, run.run_id, {exit_code: launchError ? null : code, signal, error: launchError, log_path: log});
    console.log(JSON.stringify({task_id: manifest.task_id, run_id: run.run_id, status: 'REVIEW_DUE', exit_code: code, signal}));
    process.exitCode = launchError ? 1 : (code ?? 1);
    resolve();
  }));
}
if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  main(process.argv.slice(2)).catch(error => {console.error(error.message); process.exitCode = 2;});
}
