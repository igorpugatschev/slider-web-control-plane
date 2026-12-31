#!/usr/bin/env node
// Telemetry MCP: read-only ответы моделям и сервис просмотра для пользователя.
// Сбор выполняет плагин телеметрии (глобальный + проектный); этот сервер
// при старте поднимает viewer (http://127.0.0.1:4867/) и отвечает на
// инструменты models: статус, цепочки работ, полный отчёт. Сырые payload,
// тексты диалогов и команд не выдаются — только агрегаты контракта v2.
import readline from 'node:readline';
import net from 'node:net';
import path from 'node:path';
import { spawn } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import core from './lib/agent-telemetry.cjs';
import { buildReport } from './agent-telemetry-viewer.mjs';

const here = path.dirname(fileURLToPath(import.meta.url));
const args = process.argv.slice(2);
const option = (name, fallback) => args.includes(name) ? args[args.indexOf(name) + 1] : fallback;
const stateDir = option('--state-dir', core.DEFAULT_STATE);
const days = Number(option('--days', '7'));
const port = Number(option('--port', '4867'));
const spawnViewer = !args.includes('--no-viewer');

if (!Number.isInteger(days) || days < 1 || days > 30) {
  console.error(JSON.stringify({ status: 'FAILED', reason: 'DAYS_RANGE' }));
  process.exitCode = 1;
  process.exit(1);
}

function report(query = {}) {
  const window = Number.isInteger(query.days) && query.days >= 1 && query.days <= 30 ? query.days : days;
  return buildReport(stateDir, window);
}

const TOOL_DEFS = [
  { name: 'telemetry_status', description: 'Состояние сбора телеметрии: включённость, схема хранилища, время последнего события, маркеры неполноты. Без параметров.',
    inputSchema: { type: 'object', additionalProperties: false, properties: {} } },
  { name: 'telemetry_chains', description: 'Цепочки работ по сессиям: задача (explicit > ветка > путь), сегменты промпт → навыки → инструменты. Опционально days (1..30).',
    inputSchema: { type: 'object', additionalProperties: false, properties: { days: { type: 'integer', minimum: 1, maximum: 30 } } } },
  { name: 'telemetry_report', description: 'Полный read-only отчёт analyze (события по типам, целостность пар, latency/cost/policy, ограничения). Опционально days (1..30).',
    inputSchema: { type: 'object', additionalProperties: false, properties: { days: { type: 'integer', minimum: 1, maximum: 30 } } } },
  { name: 'telemetry_metrics', description: 'Метрики качества решений: precision/recall/F1 по вердиктам, findings и tool-ошибкам с coverage, порогами и Wilson-интервалами. Опционально days (1..30).',
    inputSchema: { type: 'object', additionalProperties: false, properties: { days: { type: 'integer', minimum: 1, maximum: 30 } } } },
];

function statusView() {
  const view = report(), { health } = view, r = view.report;
  return { ...health, event_count: r.event_count, window_first: r.window?.first ?? null,
    window_last: r.window?.last ?? null,
    chains_sessions: r.chains?.sessions_total ?? 0,
    capabilities: r.capabilities };
}

function toolResult(name, query) {
  if (name === 'telemetry_status') return statusView();
  if (name === 'telemetry_chains') return report(query).report.chains;
  if (name === 'telemetry_report') return report(query);
  if (name === 'telemetry_metrics') return report(query).report.metrics;
  return null;
}

// Viewer поднимается один раз и переживает закрытие сессии (detached).
function viewerListening() {
  return new Promise((resolve) => {
    const probe = net.connect({ host: '127.0.0.1', port, timeout: 500 });
    probe.once('connect', () => { probe.destroy(); resolve(true); });
    probe.once('timeout', () => { probe.destroy(); resolve(false); });
    probe.once('error', () => resolve(false));
  });
}

async function ensureViewer() {
  if (!spawnViewer) return;
  try {
    if (await viewerListening()) return;
    const child = spawn(process.execPath, [path.join(here, 'agent-telemetry-viewer.mjs'),
      '--state-dir', stateDir, '--port', String(port), '--days', String(days)],
    { detached: true, stdio: 'ignore' });
    child.unref();
  } catch { /* просмотр не обязателен для инструментов MCP */ }
}

function handle(method, id, params) {
  if (method === 'initialize') return { jsonrpc: '2.0', id, result: {
    protocolVersion: typeof params?.protocolVersion === 'string' ? params.protocolVersion : '2024-11-05',
    capabilities: { tools: {} }, serverInfo: { name: 'slider-telemetry', version: '1.0.0' } } };
  if (method === 'ping') return { jsonrpc: '2.0', id, result: {} };
  if (method === 'tools/list') return { jsonrpc: '2.0', id, result: { tools: TOOL_DEFS } };
  if (method === 'tools/call') {
    const name = params?.name;
    try {
      const data = toolResult(name, params?.arguments || {});
      if (data === null) return { jsonrpc: '2.0', id, error: { code: -32602, message: `неизвестный инструмент: ${name}` } };
      return { jsonrpc: '2.0', id, result: { content: [{ type: 'text', text: JSON.stringify(data) }] } };
    } catch (error) {
      const reason = ['DAYS_RANGE', 'UNSAFE_STORAGE'].includes(error?.message) ? error.message : 'ANALYSIS_UNAVAILABLE';
      return { jsonrpc: '2.0', id, result: { content: [{ type: 'text', text: JSON.stringify({ status: 'FAILED', reason }) }], isError: true } };
    }
  }
  return { jsonrpc: '2.0', id, error: { code: -32601, message: `метод не поддерживается: ${method}` } };
}

// Каждый ответ обязан быть кадром JSON-RPC 2.0: без поля jsonrpc клиент MCP
// отбрасывает ответ. Уведомления (без id) ответа не создают.
const lines = readline.createInterface({ input: process.stdin, terminal: false });
lines.on('line', (line) => {
  if (!line.trim()) return;
  let frame;
  try { frame = JSON.parse(line); } catch { return; }
  if (frame == null || typeof frame !== 'object') return;
  if (frame.method === 'notifications/initialized') { void ensureViewer(); return; }
  if (typeof frame.method !== 'string') return;
  if (frame.id === undefined) return;
  process.stdout.write(JSON.stringify(handle(frame.method, frame.id, frame.params)) + '\n');
});
