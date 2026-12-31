import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {createRequire} from 'node:module';
import test from 'node:test';

const {validatePolicy} = createRequire(import.meta.url)('../check-agent-execution-policy.js');
const current = JSON.parse(readFileSync(new URL('../../configs/agent-execution-policy.json', import.meta.url), 'utf8'));

test('действующий контракт допускает выбор клиента и модели специалистом', () => {
  assert.deepEqual(validatePolicy(current), []);
});

for (const [name, mutate] of [
  ['монополию клиента', p => { p.primary_client_selection = 'codex-only'; }],
  ['глобальный QA-lock', p => { p.orchestrators.global_qa_lock = true; }],
  ['legacy lock писателя', p => { p.orchestrators.single_writer_lock = 'scripts/qa-orchestrator-lock.sh'; }],
  ['изоляцию писателей', p => { p.orchestrators.writer_isolation = true; }],
  ['lease на всю сессию', p => { p.orchestrators.delivery_lock_scope = 'session'; }],
  ['обязательную модель', p => { p.primary_model_selection = 'fixed-model'; }],
  ['разрешённые прямые API-вызовы', p => { p.delegation.direct_model_api_calls = true; }],
  ['неподдерживаемый backend', p => { p.delegation.backend = 'unsupported'; }],
  ['автоматический fallback', p => { p.delegation.automatic_provider_fallback = true; }],
  ['OpenCode по умолчанию', p => { p.orchestrators.secondary_activation = 'default'; }],
  ['автоматический выбор сессии', p => { p.orchestrators.session_selection = 'automatic'; }],
  ['создание сессии', p => { p.orchestrators.session_creation = true; }],
  ['автоматический выбор модели', p => { p.orchestrators.model_selection = 'automatic'; }],
  ['неизвестную версию', p => { p.schema_version = 2; }],
]) {
  test(`отклоняет ${name}`, () => {
    const policy = structuredClone(current);
    mutate(policy);
    assert.notEqual(validatePolicy(policy).length, 0);
  });
}

test('неполный контракт не включает permissive defaults', () => {
  assert.notEqual(validatePolicy({}).length, 0);
  assert.notEqual(validatePolicy(null).length, 0);
});
