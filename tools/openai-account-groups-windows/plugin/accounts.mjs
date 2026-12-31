import { readFile } from 'node:fs/promises';

// В этом файле привязок нет токенов. Ошибки не включают содержимое конфигурации.
export async function loadAccounts(file = new URL('./accounts.json', import.meta.url)) {
  try {
    const accounts = JSON.parse((await readFile(file, 'utf8')).replace(/^\uFEFF/, ''));
    const keys = new Set(['providerID', 'label', 'modelLabel', 'email', 'credentialID']);
    if (!Array.isArray(accounts) || accounts.length !== 2) throw new Error();
    for (const [index, account] of accounts.entries()) {
      if (!account || Object.keys(account).some(key => !keys.has(key)) ||
          account.providerID !== ['openai', 'openai-chatgpt'][index] ||
          account.label !== ['Codex', 'ChatGPT'][index] ||
          !['label', 'email', 'credentialID'].every(key => typeof account[key] === 'string' && account[key].trim()) ||
          !/^[^@\s]+@[^@\s]+$/.test(account.email) ||
          !/^cred_[A-Za-z0-9]+$/.test(account.credentialID) ||
          (account.modelLabel !== undefined && account.modelLabel !==
            (index === 0 ? 'Codex' : `ChatGPT: ${account.email}`))) throw new Error();
    }
    if (accounts[0].credentialID === accounts[1].credentialID ||
        accounts[0].email.toLowerCase() === accounts[1].email.toLowerCase()) throw new Error();
    return accounts;
  } catch {
    throw new Error('Нужен корректный accounts.json с двумя разными локальными OAuth-привязками. Запустите установщик; токены в этот файл не добавляйте.');
  }
}
