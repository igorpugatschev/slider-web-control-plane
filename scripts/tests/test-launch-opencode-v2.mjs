import { test } from 'node:test';
import assert from 'node:assert/strict';
import { launchPlan, prepareSession, runtimeReady } from '../launch-opencode-qa-v2.mjs';

const id = 'ses_f03859aecffe3IN8NAToiYeV1f';
const model = 'ExampleOrg-Corporate/GLM-5.3-Flash';
const plan = launchPlan(['--session', id, '--model', model]);
test('готовность требует обязательные плагины и terminal MCP: пустой, pending и failed не PASS', () => {
  const plugins = { data: ['slider.figma-context-gate', 'slider.skill-router', 'example-org']
    .map(id => ({ id, state: { status: 'active' } })) };
  const mcp = { data: ['gitlab', 'slider-context', 'playwright']
    .map(name => ({ name, status: { status: 'connected' } })) };
  assert(runtimeReady(plugins, mcp));
  const graphUnavailable = structuredClone(mcp);
  graphUnavailable.data.push({ name: 'graphify', status: { status: 'failed' } });
  assert(runtimeReady(plugins, graphUnavailable), 'недоступный Graphify допускает штатный fallback');
  assert(!runtimeReady({ data: [] }, { data: [] }));
  for (const status of ['pending', 'failed', 'disabled']) {
    const changed = structuredClone(mcp);
    changed.data[0].status.status = status;
    assert(!runtimeReady(plugins, changed));
  }
  assert(!runtimeReady({ data: plugins.data.slice(1) }, mcp));
  mcp.data.push({ name: 'figma', status: { status: 'disabled' } });
  assert(runtimeReady(plugins, mcp));
});
test('V2 разделяет server/TUI flags, сохраняет сессию и loopback', () => {
  assert.deepEqual(plan.serverArgs, ['serve', '--hostname', '127.0.0.1', '--port', '4096']);
  assert.deepEqual(plan.clientArgs, ['--server', 'http://127.0.0.1:4096', '--session', id]);
  assert.throws(() => launchPlan(['--hostname', '0.0.0.0']));
  assert.throws(() => launchPlan(['--port', '65536']));
  assert.throws(() => launchPlan(['--session', id, '--model', 'other/model']));
});
test('отсутствующую сессию не создаёт и модель не вызывает', async () => {
  const calls = [];
  await assert.rejects(prepareSession(plan, async url => { calls.push(url); throw Error('HTTP 404'); }));
  assert.deepEqual(calls, [`/api/session/${id}`]);
});
test('уже выбранную модель не меняет', async () => {
  let calls = 0;
  await prepareSession(plan, async () => { calls++; return { data: { id, model: { providerID: 'ExampleOrg-Corporate', id: 'GLM-5.3-Flash' } } }; });
  assert.equal(calls, 1);
});
test('занятая сессия блокирует смену модели', async () => {
  await assert.rejects(prepareSession(plan, async url => url.endsWith('/active')
    ? { data: { [id]: {} } } : { data: { id, model: { id: 'old' } } }), /занята/);
});
test('смена модели подтверждается read-back, без prompt или create', async () => {
  const calls = []; let selected = false;
  await prepareSession(plan, async (url, init) => {
    calls.push(url);
    if (init) { assert.equal(init.method, 'POST'); selected = true; return null; }
    return url.endsWith('/active') ? { data: {} } : { data: { id, model: selected
      ? { providerID: 'ExampleOrg-Corporate', id: 'GLM-5.3-Flash' } : { id: 'old' } } };
  });
  assert.deepEqual(calls, [`/api/session/${id}`, '/api/session/active', `/api/session/${id}/model`, `/api/session/${id}`]);
});
