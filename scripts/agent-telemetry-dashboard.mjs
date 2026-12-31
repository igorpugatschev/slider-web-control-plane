#!/usr/bin/env node
// Локальный интерфейс: только GET, loopback, штатная БД только для чтения.
import http from 'node:http';
import fs from 'node:fs';
import path from 'node:path';
import { pathToFileURL } from 'node:url';
import core from './lib/agent-telemetry.cjs';
import dashboard from './lib/agent-telemetry-dashboard.cjs';

const assets = new Map([['/', ['index.html', 'text/html']], ['/dashboard.js', ['dashboard.js', 'text/javascript']],
  ['/dashboard.css', ['dashboard.css', 'text/css']], ['/favicon.svg', ['favicon.svg', 'image/svg+xml']]]);
const root = path.join(import.meta.dirname, '../tools/agent-telemetry-dashboard');

export function createDashboardServer({ stateDir = core.DEFAULT_STATE } = {}) {
  return http.createServer((req, res) => {
    const origin = `http://127.0.0.1:${req.socket.localPort}`;
    res.setHeader('Cache-Control', 'no-store');
    res.setHeader('X-Content-Type-Options', 'nosniff');
    res.setHeader('Content-Security-Policy', "default-src 'self'; script-src 'self'; style-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'");
    const send = (code, value, type = 'application/json') => {
      res.writeHead(code, { 'Content-Type': `${type}; charset=utf-8` });
      res.end(type === 'application/json' ? JSON.stringify(value) : value);
    };
    if (req.headers.host !== origin.slice(7) || (req.headers.origin && req.headers.origin !== origin)
      || req.headers['sec-fetch-site'] === 'cross-site') return send(403, { error: 'Доступ только с локальной страницы.' });
    if (req.method !== 'GET') return send(405, { error: 'Разрешено только чтение (GET).' });
    try {
      const url = new URL(req.url, origin);
      if (assets.has(url.pathname)) {
        const [file, type] = assets.get(url.pathname);
        return send(200, fs.readFileSync(path.join(root, file)), type);
      }
      if (url.pathname === '/api/history') return send(200, dashboard.history(stateDir, url.searchParams));
      if (url.pathname === '/api/trace') return send(200, dashboard.trace(stateDir, url.searchParams.get('session') || '', url.searchParams.get('client')));
      return send(404, { error: 'Страница не найдена. Вернитесь на /.' });
    } catch (error) {
      const code = error.message === 'BAD_QUERY' ? 400 : error.message === 'SESSION_NOT_FOUND' ? 404 : 503;
      return send(code, { error: code === 400 ? 'Некорректные фильтры.' : code === 404 ? 'Сессия не найдена.'
        : 'Хранилище недоступно. Проверьте agent-telemetry.mjs status и права локальной БД; обновите страницу.' });
    }
  });
}

if (process.argv[1] && import.meta.url === pathToFileURL(path.resolve(process.argv[1])).href) {
  const args = process.argv.slice(2);
  let port = 4868, stateDir = core.DEFAULT_STATE;
  try {
    for (let i = 0; i < args.length; i++) {
      if (args[i] === '--port' && /^\d+$/.test(args[i + 1] || '')) port = Number(args[++i]);
      else if (args[i] === '--state-dir' && args[i + 1]) stateDir = path.resolve(args[++i]);
      else throw new Error('Аргументы: --port 4868 --state-dir <локальный каталог>');
    }
    if (!Number.isInteger(port) || port < 1024 || port > 65535) throw new Error('Порт должен быть от 1024 до 65535');
    const server = createDashboardServer({ stateDir });
    server.on('error', () => { console.error('Не удалось запустить интерфейс: проверьте, свободен ли порт.'); process.exitCode = 1; });
    server.listen(port, '127.0.0.1', () => console.log(`Телеметрия (только чтение): http://127.0.0.1:${port} · остановка Ctrl+C`));
  } catch (error) { console.error(error.message); process.exitCode = 1; }
}
