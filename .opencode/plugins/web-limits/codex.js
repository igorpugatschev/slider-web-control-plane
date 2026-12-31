import { spawn } from 'node:child_process';
import { existsSync } from 'node:fs';
import { homedir } from 'node:os';
import { join } from 'node:path';
import { createInterface } from 'node:readline';

function executable() {
  if (process.platform !== 'win32') return 'codex';
  // Установка через npm добавляет в PATH обёртку cmd. Запускаем сам CLI без shell.
  if (process.env.APPDATA && process.arch === 'x64') {
    const binary = join(process.env.APPDATA, 'npm/node_modules/@openai/codex/node_modules',
      '@openai/codex-win32-x64/vendor/x86_64-pc-windows-msvc/bin/codex.exe');
    if (existsSync(binary)) return binary;
  }
  return 'codex.exe';
}

export async function withCodex(run) {
  const child = spawn(executable(), ['app-server', '--stdio'], {
    cwd: homedir(), windowsHide: true, stdio: ['pipe', 'pipe', 'ignore'],
  });
  const lines = createInterface({ input: child.stdout, crlfDelay: Infinity });
  const messages = lines[Symbol.asyncIterator]();
  let id = 0;
  const send = message => child.stdin.write(JSON.stringify(message) + '\n');
  async function call(method, params) {
    send({ id: ++id, method, params });
    for (;;) {
      const line = await messages.next();
      if (line.done) throw new Error('EOF');
      const reply = JSON.parse(line.value);
      if (reply.id !== id) continue;
      if (reply.error) throw new Error(reply.error.message);
      return reply.result;
    }
  }
  let timer;
  const failure = new Promise((_, reject) => {
    child.once('error', reject);
    child.stdin.on('error', reject);
    timer = setTimeout(() => reject(new Error('timeout')), 15000);
  });
  async function read() {
    await call('initialize', { clientInfo: { name: 'web-limits', version: '1.0.1' } });
    send({ method: 'initialized' });
    return run(call);
  }
  try {
    return await Promise.race([failure, read()]);
  } finally {
    clearTimeout(timer);
    lines.close();
    child.stdin.end();
    if (child.pid && child.exitCode === null) child.kill();
  }
}
