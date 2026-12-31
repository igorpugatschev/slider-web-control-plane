#!/usr/bin/env node
// Codex: stdout и stderr всегда пусты, телеметрия не управляет исполнением.
const fs = require('node:fs');
const telemetry = require('./lib/agent-telemetry.cjs');
try {
  const collector = telemetry.createCollector({ client: 'codex', directory: process.cwd() });
  if (collector.enabled) {
    const event = JSON.parse(fs.readFileSync(0, 'utf8'));
    telemetry.observeCodex(collector, event);
    collector.close();
  }
} catch {}
