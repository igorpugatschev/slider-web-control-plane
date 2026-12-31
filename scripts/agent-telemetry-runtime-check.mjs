#!/usr/bin/env node
// Приёмка в одноразовом runtime: локальная HTTP-фикстура, без модели и рабочей БД.
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import http from 'node:http';
import { createHash } from 'node:crypto';
import { spawn, execFileSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import core from './lib/agent-telemetry.cjs';
import { analyzePolicy } from './lib/agent-telemetry-policy.mjs';

const policyMode = process.argv.includes('--policy');

const root = fs.mkdtempSync(path.join(os.tmpdir(), 'telemetry-native-'));
const adapter = fileURLToPath(new URL('./lib/agent-telemetry-opencode-next.mjs', import.meta.url));
const children = new Set();
const stopChildren = () => { for (const child of children) { try { process.kill(-child.pid, 'SIGKILL'); } catch {} } };
const emergency = () => { stopChildren(); fixture.closeAllConnections(); fs.rmSync(root, { recursive: true, force: true }); process.exit(1); };
const deadline = setTimeout(emergency, 90000);
process.once('SIGTERM', emergency); process.once('SIGINT', emergency);
let requests = 0, retryArmed = false, retries = 0, tools = 0;
const fixture = http.createServer(async (req, res) => {
  let raw = ''; for await (const part of req) { raw += part; if (raw.length > 2000000) { res.writeHead(413).end(); return; } }
  if (!req.url.endsWith('/chat/completions')) { res.writeHead(404).end(); return; }
  const body = JSON.parse(raw); requests++;
  if (retryArmed) { retryArmed = false; retries++; res.writeHead(429, { 'content-type': 'application/json', 'retry-after': '1' }).end(JSON.stringify({ error: { message: 'fixture rate limit', type: 'rate_limit_error' } })); return; }
  const last = body.messages.at(-1);
  const read = body.tools?.find(t => t.function.name === 'read');
  const call = read && last?.role === 'user';
  const args = read?.function.parameters?.properties || {};
  const input = { [Object.hasOwn(args, 'filePath') ? 'filePath' : 'path']: path.join(root, 'fixture.txt'), offset: 1, limit: 2 };
  const delta = call ? { role: 'assistant', tool_calls: [{ index: 0, id: `fixture_${tools++}`, type: 'function', function: { name: 'read', arguments: JSON.stringify(input) } }] } : { role: 'assistant', content: 'fixture complete' };
  const chunk = (d, finish = null, usage) => ({ id: 'fixture', object: 'chat.completion.chunk', created: 1, model: 'fixture', choices: [{ index: 0, delta: d, finish_reason: finish }], ...(usage ? { usage } : {}) });
  if (body.stream) {
    res.writeHead(200, { 'content-type': 'text/event-stream' });
    res.write(`data: ${JSON.stringify(chunk(delta))}\n\n`);
    res.end(`data: ${JSON.stringify(chunk({}, call ? 'tool_calls' : 'stop', { prompt_tokens: 10, completion_tokens: 2, total_tokens: 12 }))}\n\ndata: [DONE]\n\n`);
  } else {
    res.writeHead(200, { 'content-type': 'application/json' }).end(JSON.stringify({ id: 'fixture', model: 'fixture', choices: [{ index: 0, message: { ...delta, ...(call ? { tool_calls: delta.tool_calls.map(({ index, ...c }) => c) } : {}) }, finish_reason: call ? 'tool_calls' : 'stop' }], usage: { prompt_tokens: 10, completion_tokens: 2, total_tokens: 12 } }));
  }
});
try {
  fs.writeFileSync(path.join(root, 'fixture.txt'), 'fixture first\nfixture second\n');
  await new Promise(resolve => fixture.listen(0, '127.0.0.1', resolve));
  const samples = [];
  for (const [round, enabled] of (policyMode ? [false, true] : [false, true, true, false]).entries()) {
    const home = path.join(root, `${round}-${enabled ? 'on' : 'off'}`), project = path.join(home, 'project');
    fs.mkdirSync(path.join(project, '.opencode/plugins'), { recursive: true });
    const state = path.join(home, '.local/state/slider-agent-telemetry'); core.setup(state);
    fs.writeFileSync(path.join(state, 'config.json'), JSON.stringify({ ...core.settings(state), enabled }));
    fs.writeFileSync(path.join(project, '.opencode/plugins/telemetry.js'), `export {default} from ${JSON.stringify(adapter)};`);
    fs.writeFileSync(path.join(project, 'opencode.json'), JSON.stringify({
      model: 'fixture/fixture', permissions: policyMode ? { read: 'ask', edit: 'deny', webfetch: 'allow' } : { read: 'allow' },
      providers: { fixture: { name: 'Fixture', env: ['FIXTURE_API_KEY'], package: '@opencode/ai/providers/openai-compatible', settings: { baseURL: `http://127.0.0.1:${fixture.address().port}/v1` }, models: { fixture: { name: 'Fixture' } } } },
    }));
    const child = spawn('/usr/bin/time', ['-l', '/opt/homebrew/bin/opencode', 'serve', '--hostname', '127.0.0.1', '--port', '0'], {
      detached: true,
      cwd: project, env: { PATH: process.env.PATH, HOME: home, TMPDIR: root, XDG_CONFIG_HOME: path.join(home, 'config'), XDG_DATA_HOME: path.join(home, 'data'), XDG_CACHE_HOME: path.join(home, 'cache'), FIXTURE_API_KEY: 'fixture-only' },
    }); children.add(child);
    let output = '';
    const address = await new Promise((resolve, reject) => {
      const timer = setTimeout(() => reject(new Error('RUNTIME_START_TIMEOUT')), 20000);
      for (const stream of [child.stdout, child.stderr]) stream.on('data', part => {
        output = (output + part).slice(-32768);
        const url = output.match(/http:\/\/127\.0\.0\.1:\d+/)?.[0], password = output.match(/server password[: ]+([^\s]+)/)?.[1];
        if (url && password) { clearTimeout(timer); resolve({ url, password }); }
      });
      child.once('exit', () => { clearTimeout(timer); reject(new Error('RUNTIME_EXITED')); });
    });
    const api = async (method, route, data) => {
      const response = await fetch(address.url + route, { method, headers: { authorization: `Basic ${Buffer.from(`opencode:${address.password}`).toString('base64')}`, 'content-type': 'application/json' }, body: data === undefined ? undefined : JSON.stringify(data), signal: AbortSignal.timeout(20000) });
      if (!response.ok) throw new Error(`API_${response.status}`);
      return response.status === 204 ? null : response.json();
    };
    const info = await api('GET', '/api/info');
    const session = (await api('POST', '/api/session', { location: { directory: project }, model: { providerID: 'fixture', id: 'fixture' }, title: 'telemetry fixture',
      ...(policyMode ? { permissions: [{ action: 'read', resource: '*', effect: 'ask' }, { action: 'edit', resource: '*', effect: 'deny' }, { action: 'webfetch', resource: '*', effect: 'allow' }] } : {}) })).data;
    execFileSync(process.execPath, [fileURLToPath(new URL('./agent-telemetry-bind.mjs', import.meta.url)), '--state-dir', state,
      '--session', session.id, '--task', '1', '--phase', 'verification', '--evidence-ref', 'native-fixture'], { stdio: 'pipe' });
    if (policyMode) {
      const route = `/api/session/${session.id}/permission`;
      await api('POST', `/api/session/${session.id}/shell`, { command: 'true' });
      await new Promise(r => setTimeout(r, 250));
      const effects = [];
      let pendingCleared = true;
      for (const action of ['webfetch', 'edit']) {
        effects.push((await api('POST', route, { action, resources: ['private-resource-canary'] })).data.effect);
      }
      for (const decision of ['once', 'reject', 'always']) {
        const evaluation = api('POST', route, { action: 'read', resources: [`private-resource-canary-${decision}`] });
        let request;
        for (let i = 0; i < 200; i++) {
          request = (await api('GET', route)).data[0];
          if (request) break;
          await new Promise(r => setTimeout(r, 10));
        }
        if (!request) throw new Error('PERMISSION_REQUEST_TIMEOUT');
        await new Promise(r => setTimeout(r, 100));
        await api('POST', `${route}/${request.id}/reply`, { decision });
        effects.push((await evaluation).data.effect);
        pendingCleared &&= (await api('GET', route)).data.length === 0;
        await new Promise(r => setTimeout(r, 100));
      }
      const db = core.database(path.join(state, 'events.sqlite3'), true);
      let rows = [];
      for (let i = 0; i < 100; i++) {
        rows = db.prepare('SELECT event_id, payload FROM events ORDER BY rowid').all().map(r => ({ ...JSON.parse(r.payload), event_id: r.event_id }));
        if (!enabled || rows.filter(r => r.event_type === 'permission.replied').length === 3) break;
        await new Promise(r => setTimeout(r, 10));
      }
      const policy = analyzePolicy(rows);
      const privatePayloads = rows.every(r => !JSON.stringify(r).includes('private-resource-canary')
        && ['private-resource-canary', ...['once', 'reject', 'always'].map(d => `private-resource-canary-${d}`)]
          .every(resource => !JSON.stringify(r).includes(createHash('sha256').update(resource).digest('hex'))));
      db.close();
      const exited = new Promise(resolve => child.once('exit', resolve)); process.kill(info.pid, 'SIGTERM'); await exited; children.delete(child);
      samples.push({ enabled, version: info.version, effects, pending_cleared: pendingCleared, policy, private_payloads: privatePayloads, event_count: rows.length });
      continue;
    }
    const times = [];
    for (let n = 0; n < 31; n++) {
      const previousIdle = (await api('GET', `/api/session/${session.id}`)).data.time.idle || 0;
      const tick = performance.now();
      await api('POST', `/api/session/${session.id}/prompt`, { text: 'read fixture' });
      for (let i = 0; i < 200; i++) {
        const current = (await api('GET', `/api/session/${session.id}`)).data;
        if (current.time.idle > previousIdle && current.time.idle >= (current.time.busy || 0)) {
          if (current.outcome !== 'succeeded') throw new Error('PROMPT_FAILED');
          break;
        }
        if (i === 199) throw new Error('PROMPT_TIMEOUT');
        await new Promise(r => setTimeout(r, 25));
      }
      times.push(performance.now() - tick);
    }
    retryArmed = true;
    const previousIdle = (await api('GET', `/api/session/${session.id}`)).data.time.idle;
    await api('POST', `/api/session/${session.id}/prompt`, { text: 'read fixture after retry' });
    for (let i = 0; i < 400; i++) {
      const current = (await api('GET', `/api/session/${session.id}`)).data;
      if (current.time.idle > previousIdle && current.outcome === 'succeeded') break;
      if (i === 399) throw new Error('RETRY_TIMEOUT');
      await new Promise(r => setTimeout(r, 25));
    }
    const current = (await api('GET', `/api/session/${session.id}`)).data;
    // Проверяем уже доставленные кумулятивные данные, а не только доступность API.
    const db = core.database(path.join(state, 'events.sqlite3'), true);
    const counts = db.prepare('SELECT event_type, COUNT(*) AS n FROM events GROUP BY event_type').all();
    const latest = db.prepare("SELECT payload FROM events WHERE event_type='usage.snapshot' ORDER BY observed_at DESC, rowid DESC LIMIT 1").get();
    const usage = latest && JSON.parse(latest.payload);
    const retry = db.prepare("SELECT payload FROM events WHERE event_type='retry.scheduled' LIMIT 1").get();
    const versioned = Number(db.prepare("SELECT COUNT(*) AS n FROM events WHERE event_type='context.read' AND json_extract(payload,'$.context_version') IS NOT NULL").get().n);
    const boundReads = Number(db.prepare("SELECT COUNT(*) AS n FROM events WHERE event_type='context.read' AND json_extract(payload,'$.task_id')='1' AND json_extract(payload,'$.phase')='verification'").get().n);
    const safe = db.prepare('SELECT payload FROM events').all().every(r => !r.payload.includes(root)
      && !/fixture first|fixture second|fixture complete|fixture-only/.test(r.payload));
    const match = !enabled || (usage?.cost_usd === current.cost && ['input', 'output', 'reasoning'].every(k => usage.tokens[k] === current.tokens[k]) && usage.tokens.cache_read === current.tokens.cache.read && usage.tokens.cache_write === current.tokens.cache.write);
    db.close();
    const exited = new Promise(resolve => child.once('exit', resolve)); process.kill(info.pid, 'SIGTERM'); await exited; children.delete(child);
    const resource = name => Number(output.match(new RegExp(`([0-9]+)\\s+${name}`))?.[1] ?? NaN);
    const cpu = output.match(/([0-9.]+)\s+real\s+([0-9.]+)\s+user\s+([0-9.]+)\s+sys/);
    samples.push({ enabled, version: info.version, times_ms: times.slice(1), warmup_ms: times[0], counts, usage_match: match,
      retry_category: retry ? JSON.parse(retry.payload).error_category : null,
      versioned_reads: versioned, bound_reads: boundReads, private_payloads: safe,
      resources: { user_s: cpu ? Number(cpu[2]) : null, system_s: cpu ? Number(cpu[3]) : null,
        max_rss_bytes: resource('maximum resident set size'), input_blocks: resource('block input operations'), output_blocks: resource('block output operations') } });
  }
  if (policyMode) {
    const pass = samples.every(s => JSON.stringify(s.effects) === JSON.stringify(['allow', 'deny', 'ask', 'ask', 'ask']) && s.private_payloads && s.pending_cleared)
      && samples[0].event_count === 0 && samples[1].policy.matched_pairs === 3
      && ['once', 'always', 'reject'].every(d => samples[1].policy.decisions[d] === 1)
      && samples[1].policy.requests === 3 && samples[1].policy.replies === 3
      && JSON.stringify(samples[1].policy.evaluated_snapshots) === JSON.stringify({ allow: 1, ask: 3, unknown: 0 })
      && Object.values(samples[1].policy.gaps).every(n => n === 0);
    const source = Object.fromEntries(['agent-telemetry-opencode-next.mjs', 'agent-telemetry-next.cjs', 'agent-telemetry-policy.mjs'].map(name => [name,
      createHash('sha256').update(fs.readFileSync(new URL(`./lib/${name}`, import.meta.url))).digest('hex')]));
    console.log(JSON.stringify({ status: pass ? 'PASS_NATIVE_POLICY' : 'FAIL', checked_at: new Date().toISOString(), source, samples,
      model_requests: requests, working_qa_modified: false, temporary_state_removed: true }, null, 2));
    if (!pass) process.exitCode = 1;
  } else {
  const p95 = values => [...values].sort((a, b) => a - b)[Math.ceil(values.length * .95) - 1];
  const off = samples.filter(s => !s.enabled), on = samples.filter(s => s.enabled);
  const difference = p95(on.flatMap(s => s.times_ms)) - p95(off.flatMap(s => s.times_ms));
  const pass = samples.every(s => s.usage_match) && off.every(s => s.counts.length === 0)
    && on.every(s => {
      const counts = Object.fromEntries(s.counts.map(r => [r.event_type, Number(r.n)]));
      return counts['tool.started'] === 32 && counts['tool.finished'] === 32 && counts['context.read'] === 32
        && counts['retry.scheduled'] >= 1 && s.retry_category === 'rate_limit' && s.versioned_reads === 32 && s.bound_reads === 32 && s.private_payloads
        && Object.values(s.resources).every(n => Number.isFinite(n) && n >= 0);
    }) && retries === 4 && tools === 128 && difference <= 5;
  const source = Object.fromEntries(['agent-telemetry-opencode-next.mjs', 'agent-telemetry-next.cjs'].map(name => [name,
    createHash('sha256').update(fs.readFileSync(new URL(`./lib/${name}`, import.meta.url))).digest('hex')]));
  console.log(JSON.stringify({ status: pass ? 'PASS_NATIVE_FIXTURE' : 'FAIL', checked_at: new Date().toISOString(), source, samples, requests, tools, retries,
    p95_difference_ms: difference, target_ms: 5, temporary_state_removed: true,
    limitations: ['LOCAL_PROTOCOL_FIXTURE_NOT_REAL_MODEL', 'HTTP_RUNTIME_NOT_VISUAL_UI', 'P95_DIFFERENCE_NOT_PAIRED_DELTA', 'RESOURCES_INCLUDE_STARTUP_AND_GC_VARIATION', 'IO_BLOCKS_NOT_BYTE_COUNTS', 'COMPLETION_POLL_RESOLUTION_25MS'] }, null, 2));
  if (!pass) process.exitCode = 1;
  }
} catch (error) {
  console.error(JSON.stringify({ status: 'FAILED', reason: /^[A-Z_0-9]+$/.test(error.message) ? error.message : 'NATIVE_RUNTIME_CHECK_FAILED', requests, tools })); process.exitCode = 1;
} finally {
  clearTimeout(deadline); process.removeListener('SIGTERM', emergency); process.removeListener('SIGINT', emergency);
  stopChildren();
  fixture.closeAllConnections();
  await new Promise(resolve => fixture.close(resolve)); fs.rmSync(root, { recursive: true, force: true });
}
