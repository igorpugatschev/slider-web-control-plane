#!/usr/bin/env node
// Изолированное сравнение callbacks, без модели, стенда и рабочей SQLite.
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { execFileSync } from 'node:child_process';
import core from './lib/agent-telemetry.cjs';

const home = fs.mkdtempSync(path.join(os.tmpdir(), 'slider-telemetry-benchmark-'));
try {
  const samples = [];
  for (const enabled of [false, true]) {
    const dir = path.join(home, enabled ? 'on' : 'off'), state = path.join(dir, '.local/state/slider-agent-telemetry');
    core.setup(state);
    fs.writeFileSync(path.join(state, 'config.json'), JSON.stringify({ ...core.settings(state), enabled }));
    const program = `
      import plugin from './scripts/lib/agent-telemetry-opencode-next.mjs';
      import fs from 'node:fs';
      import path from 'node:path';
      import core from './scripts/lib/agent-telemetry.cjs';
      const hooks=new Map();
      const hook=async(name,fn)=>{hooks.set(name,fn);return {dispose:async()=>{}}};
      const cleanup=await plugin.setup({location:{directory:process.cwd()},app:{version:'2.2.5'},session:{hook},tool:{hook}});
      const times=[], before=process.resourceUsage(), start=performance.now();
      for(let n=0;n<1000;n++) {
        const read=n%5===0;
        const event={sessionID:'benchmark',id:String(n),tool:read?'read':'shell',status:'completed',
          input:read?{path:'/benchmark/fixture',offset:1,limit:2000}:undefined,
          result:read?{content:'x'.repeat(65536)}:undefined};
        const tick=performance.now();
        hooks.get('execute.before')?.(event); hooks.get('execute.after')?.(event);
        times.push(performance.now()-tick);
      }
      const elapsed=performance.now()-start, after=process.resourceUsage();
      times.sort((a,b)=>a-b);
      const filename=path.join(core.DEFAULT_STATE,'events.sqlite3');
      const bytes=[filename,filename+'-wal'].reduce((s,p)=>s+(fs.existsSync(p)?fs.statSync(p).size:0),0);
      await cleanup?.();
      console.log(JSON.stringify({p95_pair_callback_ms:times[949],max_pair_callback_ms:times.at(-1),
        workload_ms:elapsed,user_cpu_us:after.userCPUTime-before.userCPUTime,system_cpu_us:after.systemCPUTime-before.systemCPUTime,
        max_rss_runtime_units:after.maxRSS,fs_read_blocks:after.fsRead-before.fsRead,fs_write_blocks:after.fsWrite-before.fsWrite,
        database_and_wal_bytes:bytes}));
    `;
    const result = JSON.parse(execFileSync('bun', ['--eval', program], {
      env: { PATH: process.env.PATH, HOME: dir, TMPDIR: os.tmpdir() }, encoding: 'utf8', timeout: 30000, maxBuffer: 65536,
    }));
    const db = core.database(path.join(state, 'events.sqlite3'), true);
    const events = Number(db.prepare('SELECT COUNT(*) AS n FROM events').get().n); db.close();
    samples.push({ enabled, ...result, events });
  }
  const p95 = samples[1].p95_pair_callback_ms - samples[0].p95_pair_callback_ms;
   const complete = samples[1].events === 2201 && samples[0].events === 0;
  console.log(JSON.stringify({ status: complete && p95 <= 5 ? 'PASS_ISOLATED_ONLY' : 'FAIL',
    workload: { tool_pairs: 1000, reads: 200, returned_text_bytes_per_read: 65536 },
    samples, incremental_p95_pair_callback_ms: p95, target_ms: 5,
    limitations: ['NOT_LIVE_QA', 'NO_MODEL_OR_ROUTER', 'NO_END_TO_END_CLIENT_LATENCY',
      'P95_DIFFERENCE_NOT_P95_OF_PAIRED_DIFFERENCES', 'RSS_NATIVE_RUNTIME_UNITS', 'IO_BLOCK_COUNTERS_NOT_SQLITE_BYTES_WRITTEN'],
  }, null, 2));
  if (!complete || p95 > 5) process.exitCode = 1;
} catch {
  console.error(JSON.stringify({ status: 'FAILED', reason: 'ISOLATED_BENCHMARK_UNAVAILABLE' })); process.exitCode = 1;
} finally { fs.rmSync(home, { recursive: true }); }
