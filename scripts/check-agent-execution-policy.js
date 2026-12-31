#!/usr/bin/env node
// Проверяет декларативные defaults; не запускает и не ограничивает LLM runtime.
const fs = require('node:fs');
const path = require('node:path');

function validatePolicy(policy) {
  const errors = [];
  if (policy?.schema_version !== 1) errors.push('Неизвестная версия execution policy');
  if (policy?.primary_client_selection !== 'operator') errors.push('Основной клиент должен выбираться специалистом');
  if (policy?.primary_model_selection !== 'operator') errors.push('Основная модель должна выбираться специалистом');
  const delegation = policy?.delegation;
  if (delegation?.backend !== 'native-subagents') errors.push('Разрешены только native-subagents');
  if (delegation?.direct_model_api_calls !== false) errors.push('Прямые API-вызовы моделей запрещены');
  if (delegation?.automatic_provider_fallback !== false) errors.push('Автоматический provider fallback запрещён');
  const orchestrators = policy?.orchestrators;
  if (orchestrators?.global_qa_lock !== false || orchestrators?.single_writer_lock !== undefined) errors.push('Глобальный QA-lock запрещён');
  if (orchestrators?.writer_isolation !== false) errors.push('Изоляция писателей не должна блокировать сессии');
  if (orchestrators?.delivery_lock_scope !== 'git-publication-only') errors.push('Main-lease ограничен Git-публикацией');
  if (orchestrators?.secondary_activation !== 'explicit_user_request') errors.push('OpenCode требует прямого указания пользователя');
  if (orchestrators?.session_selection !== 'user_manual_in_ui_or_user_supplied_session') errors.push('Сессию OpenCode указывает пользователь (вручную в UI или явным --session)');
  if (orchestrators?.session_creation !== false) errors.push('Создание сессии OpenCode агентом запрещено');
  if (orchestrators?.model_selection !== 'user_manual') errors.push('Модель OpenCode настраивает пользователь вручную');
  return errors;
}

if (require.main === module) {
  try {
    const policy = JSON.parse(fs.readFileSync(path.join(__dirname, '../configs/agent-execution-policy.json'), 'utf8'));
    const errors = validatePolicy(policy);
    if (errors.length) throw new Error(errors.join('\n'));
    console.log('AGENT EXECUTION POLICY: PASS');
  } catch (error) {
    console.error(error.message);
    process.exitCode = 1;
  }
}

module.exports = {validatePolicy};
