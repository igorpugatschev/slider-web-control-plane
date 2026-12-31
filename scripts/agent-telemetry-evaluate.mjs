#!/usr/bin/env node
// Read-only отчёт: только готовый агрегат и явно проверенная оценочная карточка.
import fs from 'node:fs';
import path from 'node:path';
import { createHash } from 'node:crypto';
import { evaluate } from './lib/agent-telemetry-evaluation.mjs';
try {
  const args = process.argv.slice(2);
  const input = flag => {
    const i = args.indexOf(flag); if (i < 0 || !args[i + 1]) throw new Error('INVALID_ARGS');
    return path.resolve(args[i + 1]);
  };
  const read = file => {
    if (fs.statSync(file).size > 8 * 1024 * 1024) throw new Error('INPUT_TOO_LARGE');
    return JSON.parse(fs.readFileSync(file, 'utf8'));
  };
  const analysis = read(input('--analysis')), filename = input('--review'), review = read(filename);
  if (!Array.isArray(review.evidence) || review.evidence.length > 100) throw new Error('INVALID_EVIDENCE');
  const evidence = {};
  for (const ref of review.evidence) {
    if (!/^[a-zA-Z0-9_-]{1,80}$/.test(ref.id) || evidence[ref.id] || !/^[a-f0-9]{64}$/.test(ref.sha256)) throw new Error('INVALID_EVIDENCE');
    let verified = false;
    try {
      const file = path.resolve(path.dirname(filename), ref.path);
      const stat = fs.statSync(file);
      if (stat.isFile() && stat.size <= 8 * 1024 * 1024) verified = createHash('sha256').update(fs.readFileSync(file)).digest('hex') === ref.sha256;
    } catch { /* Недоступный источник — пробел доказательства, не PASS. */ }
    evidence[ref.id] = { sha256: ref.sha256, verified };
  }
  console.log(JSON.stringify(evaluate(analysis, review, evidence), null, 2));
} catch {
  console.error(JSON.stringify({ status: 'BLOCKED', reason: 'INVALID_OR_UNREADABLE_EVALUATION_INPUT' }));
  process.exitCode = 1;
}
