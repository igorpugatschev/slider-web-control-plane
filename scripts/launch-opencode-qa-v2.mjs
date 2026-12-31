#!/usr/bin/env node
// Адаптер V2 для launch-opencode-qa.sh: окружение загружает shell-launcher.
import { spawn } from 'node:child_process';
import { once } from 'node:events';
import { fileURLToPath } from 'node:url';
import path from 'node:path';
import { randomBytes } from 'node:crypto';

export function launchPlan(args) {
  let hostname = '127.0.0.1', port = '4096', session, model;
  for (let i = 0; i < args.length; i++) {
    const flag = args[i], value = args[++i];
    if (!value) throw new Error(`Нет значения для ${flag}`);
    if (flag === '--hostname') hostname = value;
    else if (flag === '--port') port = value;
    else if (flag === '--session') session = value;
    else if (flag === '--model' || flag === '-m') model = value;
    else throw new Error(`Неподдерживаемый аргумент V2: ${flag}`);
  }
  if (hostname !== '127.0.0.1' || !/^\d+$/.test(port) || +port < 1 || +port > 65535) {
    throw new Error('Требуется loopback 127.0.0.1 и порт 1–65535');
  }
  if (session && !/^ses_[A-Za-z0-9]+$/.test(session)) throw new Error('Некорректный ID сессии');
  if (model && (session !== 'ses_f03859aecffe3IN8NAToiYeV1f' || model !== 'ExampleOrg-Corporate/GLM-5.3-Flash')) {
    throw new Error('Модель не соответствует закреплённой владельцем паре');
  }
  return { url: `http://${hostname}:${port}`, session, model,
    serverArgs: ['serve', '--hostname', hostname, '--port', port],
    clientArgs: ['--server', `http://${hostname}:${port}`, ...(session ? ['--session', session] : [])] };
}

export async function prepareSession(plan, request) {
  if (!plan.session) return;
  const endpoint = `/api/session/${plan.session}`;
  // V2 --session создаёт отсутствующий ID: сначала обязательно проверить GET.
  const { data } = await request(endpoint);
  if (data?.id !== plan.session) throw new Error('Не найдена ранее использованная сессия');
  if (plan.model && `${data.model?.providerID}/${data.model?.id}` !== plan.model) {
    const active = await request('/api/session/active');
    if (active.data?.[plan.session]) throw new Error('Сессия занята; модель не изменена');
    await request(`${endpoint}/model`, { method: 'POST', body: JSON.stringify({
      model: { providerID: 'ExampleOrg-Corporate', id: 'GLM-5.3-Flash' },
    }) });
    const updated = await request(endpoint);
    if (`${updated.data?.model?.providerID}/${updated.data?.model?.id}` !== plan.model) {
      throw new Error('Не удалось подтвердить выбранную модель');
    }
  }
}

export function runtimeReady(plugins, mcp) {
  const requiredPlugins = ['slider.figma-context-gate', 'slider.skill-router', 'example-org'];
  const requiredMcp = ['gitlab', 'slider-context', 'playwright'];
  return requiredPlugins.every(id => plugins.data.some(p => p.id === id && p.state.status === 'active')) &&
    plugins.data.every(p => p.state.status === 'active') &&
    requiredMcp.every(name => mcp.data.some(m => m.name === name && m.status.status === 'connected')) &&
    mcp.data.every(m => ['connected', 'disabled'].includes(m.status.status) ||
      (m.name === 'graphify' && m.status.status === 'failed'));
}

async function main() {
  const plan = launchPlan(process.argv.slice(2));
  const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
  let password = randomBytes(32).toString('hex');
  const serverEnv = { ...process.env, OPENCODE_SERVER_USERNAME: 'opencode', OPENCODE_SERVER_PASSWORD: password };
  const request = async (endpoint, init = {}) => {
    const response = await fetch(plan.url + endpoint, { ...init,
      headers: { 'Content-Type': 'application/json', Authorization: `Basic ${Buffer.from(`opencode:${password}`).toString('base64')}` },
      signal: AbortSignal.timeout(60000) });
    if (!response.ok) throw new Error(`OpenCode ${endpoint}: HTTP ${response.status}`);
    return response.status === 204 ? null : response.json();
  };
  let server, client;
  const cleanup = () => { client?.kill('SIGTERM'); server?.kill('SIGTERM'); };
  process.once('SIGTERM', cleanup);
  process.once('SIGINT', cleanup);
  try {
    // Не использовать старый сервис без проектного env: это возвращает GitLab 401.
    let existing = false;
    try { await fetch(plan.url + '/openapi.json', { signal: AbortSignal.timeout(1000) }); existing = true; }
    catch (error) { if (error.name !== 'TypeError') throw new Error('Порт не отвечает; проверьте существующий сервер'); }
    if (existing) throw new Error(`Порт ${plan.url} уже занят. Закройте прежний QA-сервер; чужие процессы не остановлены`);
    // V2 печатает служебный пароль при старте. Он остаётся только в памяти.
    server = spawn('opencode', plan.serverArgs, { cwd: root, env: serverEnv, stdio: ['ignore', 'pipe', 'ignore'] });
    let startup = '';
    server.stdout.on('data', chunk => {
      startup = (startup + chunk.toString()).slice(-4096);
      const generated = startup.match(/server password (\S+)/)?.[1];
      if (generated) password = generated;
    });
    let serverError;
    server.on('error', () => { serverError = 'Не удалось запустить сервер OpenCode'; });
    let ready = false;
    const deadline = Date.now() + 45000;
    while (Date.now() < deadline) {
      if (serverError || server.exitCode !== null || server.signalCode) throw new Error(serverError || 'Сервер OpenCode завершился до готовности');
      try { const doc = await request('/openapi.json'); ready = !!doc.paths?.['/api/session/{sessionID}']; }
      catch { /* Сервер ещё запускается; timeout не означает готовность. */ }
      if (ready) break;
      await new Promise(resolve => setTimeout(resolve, 250));
    }
    if (!ready) throw new Error('Не получено подтверждение готовности API V2');
    const query = `?${new URLSearchParams({ 'location[directory]': root })}`;
    await request('/api/location' + query);
    await request('/api/config' + query);
    await request('/api/agent' + query);
    await prepareSession(plan, request);
    {
      let plugins, mcp;
      const activationDeadline = Date.now() + 75000;
      do {
        plugins = await request('/api/plugin' + query);
        mcp = await request('/api/mcp' + query);
        if (plugins.data.some(p => p.id === 'slider.figma-context-gate') &&
            mcp.data.some(m => m.name === 'gitlab') && mcp.data.every(m => m.status.status !== 'pending')) break;
        await new Promise(resolve => setTimeout(resolve, 1000));
      } while (Date.now() < activationDeadline);
      const statuses = { session: plan.session, location: plugins.location,
        plugins: plugins.data.filter(p => p.source.type !== 'builtin').map(p => ({ id: p.id, status: p.state.status })),
        mcp: mcp.data.map(m => ({ name: m.name || m.id, status: m.status?.status || m.status })) };
      if (process.env.OPENCODE_QA_CHECK === '1' || !runtimeReady(plugins, mcp)) console.log(JSON.stringify(statuses));
      if (!runtimeReady(plugins, mcp)) {
        throw new Error('Проверка плагинов/MCP не прошла');
      }
      if (process.env.OPENCODE_QA_CHECK === '1') return;
    }
    client = spawn('opencode', plan.clientArgs, { cwd: root, env: { ...serverEnv, OPENCODE_SERVER_PASSWORD: password }, stdio: 'inherit' });
    client.on('error', () => { console.error('Не удалось запустить TUI OpenCode'); });
    const [code] = await once(client, 'exit');
    process.exitCode = code ?? 1;
  } finally { cleanup(); }
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  main().catch(error => { console.error(`OPENCODE QA V2: ${error.message}`); process.exitCode = 1; });
}
