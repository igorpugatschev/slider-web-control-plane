import assert from 'node:assert/strict';
import test from 'node:test';
import { mkdtemp, writeFile, rm } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { loadAccounts } from '../accounts.mjs';

test('файл локальных привязок: UTF-8 BOM поддерживается, опасные или неоднозначные данные отклоняются', async () => {
  const dir = await mkdtemp(join(tmpdir(), 'account-bindings-'));
  const file = join(dir, 'accounts.json');
  const accounts = [
    { providerID: 'openai', label: 'Codex', email: 'first@example.test', credentialID: 'cred_first' },
    { providerID: 'openai-chatgpt', label: 'ChatGPT', email: 'second@example.test', credentialID: 'cred_second' },
  ];
  try {
    await writeFile(file, '\uFEFF' + JSON.stringify(accounts));
    assert.deepEqual(await loadAccounts(file), accounts);
    const duplicate = structuredClone(accounts);
    duplicate[1].credentialID = duplicate[0].credentialID;
    for (const data of [
      duplicate, [], accounts.toReversed(),
      [{ ...accounts[0], access: 'sensitive-marker' }, accounts[1]],
      [{ ...accounts[0], credentialID: 'sensitive-marker' }, accounts[1]],
    ]) {
      await writeFile(file, JSON.stringify(data));
      await assert.rejects(loadAccounts(file), error =>
        error.message.includes('accounts.json') && !error.message.includes('sensitive-marker'));
    }
    await writeFile(file, '{broken sensitive-marker');
    await assert.rejects(loadAccounts(file), /Нужен корректный accounts.json/);
    await rm(file);
    await assert.rejects(loadAccounts(file), /Нужен корректный accounts.json/);
  } finally {
    await rm(dir, { recursive: true, force: true });
  }
});
