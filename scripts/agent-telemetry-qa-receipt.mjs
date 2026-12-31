#!/usr/bin/env node
// Явная запись санитизированного QA outcome receipt; диалоги и сырые evidence не читаются.
import fs from 'node:fs';
import path from 'node:path';
import { execFileSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import core from './lib/agent-telemetry.cjs';
import next from './lib/agent-telemetry-next.cjs';

const args = process.argv.slice(2);
const option = name => args.includes(name) ? args[args.indexOf(name) + 1] : null;
const stateDir = option('--state-dir') || core.DEFAULT_STATE;
const session = option('--session');
const receiptPath = option('--receipt');
const task = option('--task');
const run = option('--qa-run-id');
const phase = option('--phase');
const skill = option('--skill');
const prompts = args.flatMap((item, index) => item === '--prompt' && args[index + 1] ? [args[index + 1]] : []);
const models = args.flatMap((item, index) => item === '--model' && args[index + 1] ? [args[index + 1]] : []);
// Harness fingerprint: SHA управляющего слоя, а не тестируемого продукта.
function harnessSha() {
  try {
    const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
    const sha = execFileSync('git', ['-C', root, 'rev-parse', 'HEAD'], { encoding: 'utf8', timeout: 3000 }).trim();
    return /^[a-f0-9]{40,64}$/.test(sha) ? sha : null;
  } catch { return null; }
}
const harness = option('--harness-sha') || harnessSha();

try {
  if (!session || !/^ses_[A-Za-z0-9]+$/.test(session) || !receiptPath || !task || !run || !phase
    || (harness && !/^[a-f0-9]{40,64}$/.test(harness))) throw new Error('INVALID_ARGUMENTS');
  const receipt = JSON.parse(fs.readFileSync(path.resolve(receiptPath), 'utf8'));
  if (!receipt || typeof receipt !== 'object' || Array.isArray(receipt)) throw new Error('INVALID_RECEIPT');
  const collector = next.createCollector({ stateDir, directory: process.cwd() });
  if (!collector.enabled) throw new Error('TELEMETRY_UNAVAILABLE');
  try {
    const result = collector.record({ type: 'qa.receipt', sessionID: session, sourceID: `qa:${run}`, taskId: task, qaRunId: run,
      phase, receiptSource: 'explicit_controller',
      receipt: { ...receipt, task_id: task, qa_run_id: run, phase, active_skill: skill, prompt_refs: prompts,
        ...(harness ? { harness_sha: harness } : {}), ...(models.length ? { models } : {}) } });
    if (result !== 'INSERTED') throw new Error(result === 'DUPLICATE' ? 'DUPLICATE' : 'RECORD_FAILED');
    console.log(JSON.stringify({ status: 'RECORDED', qa_run_id: run, task_id: task, phase, active_skill: skill, prompt_refs: prompts }));
  } finally { collector.close(); }
} catch (error) {
  console.error(JSON.stringify({ status: 'FAILED', reason: ['INVALID_ARGUMENTS', 'INVALID_RECEIPT', 'TELEMETRY_UNAVAILABLE', 'DUPLICATE', 'RECORD_FAILED'].includes(error.message) ? error.message : 'RECEIPT_UNAVAILABLE' }));
  process.exitCode = 1;
}
