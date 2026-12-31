// Наблюдатель пилота. Пишет только в .reports, не выдаёт продуктовый verdict.
import fs from "node:fs";
import path from "node:path";
import {createHash} from "node:crypto";
import {fileURLToPath} from "node:url";
import {precheckExpectations} from "./qa-expectations.mjs";
import {appendRecord, parseLedger, verifyLedger, expectationClosure} from "./qa-evidence-ledger.mjs";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../.reports");
const read = (file, fallback) => fs.existsSync(file) ? JSON.parse(fs.readFileSync(file, "utf8")) : fallback;
const hash = value => createHash("sha256").update(value).digest("hex");
function save(file, data) {
  fs.mkdirSync(path.dirname(file), {recursive:true, mode:0o700});
  const tmp = `${file}.${process.pid}.tmp`;
  fs.writeFileSync(tmp, JSON.stringify(data, null, 2) + "\n", {mode:0o600});
  fs.renameSync(tmp, file);
}

function design(state, gaps) {
  const expectations = [];
  for (const req of state.requirements ?? []) {
    if (req.actionable === false) continue;
    const oracle = state.oracle_decisions?.find(o => o.id === req.oracle_id && o.requirement_id === req.id);
    const scenarios = state.scenarios?.filter(s => s.requirement_ids?.includes(req.id)
      && s.status !== "EXCLUDED" && s.check_role !== "diagnostic") ?? [];
    if (!scenarios.length || oracle?.status !== "CONFIRMED" || !oracle.expected_result) {
      gaps.push(`ORACLE_OR_SCENARIO:${req.id}`);
      continue;
    }
    for (const s of scenarios) {
      const priority = req.priority ?? s.priority;
      const manual = s.manual === true || s.automation?.status === "MANUAL";
      const waived = manual || ["P2", "P3"].includes(priority);
      if (waived && !s.waiver) gaps.push(`WAIVER_REQUIRED:${s.id}`);
      if ((s.required === false || s.adjacent) && !s.scope_reason?.trim()) gaps.push(`SCOPE_REASON:${s.id}`);
      const id = `EXP-${req.id}-${s.id}`;
      expectations.push({id, requirement_id:req.id, oracle_decision_id:oracle.id, priority,
        statement:s.expected_result || oracle.expected_result, scenario_ids:[s.id],
        evidence:{kind:manual ? "manual" : s.automation?.nodeid ? "test" : "runtime",
          relation:"latest_seq", min_records:1, required_fields:["status","basis_id","artifact_ref"]},
        status:waived && s.waiver ? "waived" : "pending", waiver:waived ? s.waiver ?? null : null});
    }
  }
  const seen = new Set();
  for (const e of expectations) {
    const key = JSON.stringify([e.requirement_id, e.statement.trim().toLowerCase(), e.evidence.kind]);
    if (seen.has(key)) gaps.push(`CHECK_DUPLICATE:${e.id}`);
    seen.add(key);
  }
  return {schema_version:1, task_id:String(state.task.task_id), basis_id:state.task.basis_id, expectations};
}

function evidenceFor(event, state, s, e) {
  const basis = state.task.basis_id;
  if (e.status === "waived") return {kind:"waiver", status:"WAIVED", waiver:e.waiver};
  if (event.action === "pytest") {
    if (e.evidence.kind !== "test") return;
    const reports = event.events.filter(r => r.kind === "report" && r.test_id === hash(s.automation.nodeid));
    if (!reports.length) return;
    const calls = reports.filter(r => r.when === "call");
    const status = reports.some(r => r.outcome === "failed") ? "FAIL"
      : event.finished && event.returncode === 0 && calls.length && reports.every(r => r.outcome === "passed")
        ? "PASS" : "BLOCKED";
    return {kind:"test", status, artifact_ref:`context-runs/${event.execution_id}/results.json`};
  }
  const result = e.evidence.kind === "test" ? s.automation : s.execution;
  if (result?.basis_id === basis && result.evidence_ref && result.run_id === event.run &&
      ["checkpoint_stage","complete_stage","sync"].includes(event.action)) {
    return {kind:e.evidence.kind, status:result.status ?? s.status, artifact_ref:result.evidence_ref};
  }
  const matches = (event.observations ?? []).filter(o => o?.scenario_id === s.id &&
    o.requirement_id === e.requirement_id && o.basis_id === basis && o.kind === e.evidence.kind);
  if (matches.length === 1 && event.ref && event.sha) return {kind:e.evidence.kind, status:matches[0].status,
    author:matches[0].author === "reviewer" ? "reviewer" : "controller", artifact_ref:event.ref};
}

function reconcile(base, state, event, snapshot) {
  const gaps = snapshot.gaps;
  const doc = design(state, gaps);
  const errors = precheckExpectations(doc, state);
  if (errors.length) { gaps.push(...errors); return; }
  const directory = path.join(base, event.task, "grace7", event.phase, event.run, doc.basis_id);
  const file = path.join(directory, "expectations.json");
  const ledger = path.join(directory, "evidence.jsonl");
  const previous = read(file, null);
  if (previous && JSON.stringify(previous) !== JSON.stringify(doc)) {
    gaps.push("DESIGN_CHANGED_WITHOUT_NEW_BASIS");
    return;
  }
  if (!previous && !gaps.some(g => g.startsWith("ORACLE_OR_SCENARIO"))) save(file, doc);
  if (!previous && !fs.existsSync(file)) return;
  const records = fs.existsSync(ledger) ? parseLedger(fs.readFileSync(ledger,"utf8")) : [];
  if (verifyLedger(records).length) throw new Error("INVALID_LEDGER");
  snapshot.expectations = doc.expectations.length;
  snapshot.closed = 0;
  snapshot.waived = 0;
  const linked = new Set();
  snapshot.covered = [];
  for (const e of doc.expectations) {
    const s = state.scenarios.find(item => item.id === e.scenario_ids[0]);
    const result = evidenceFor(event, state, s, e);
    const existing = records.filter(r => r.expectation_id === e.id && r.kind === result?.kind);
    if (result && ["PASS","FAIL","BLOCKED","WAIVED"].includes(result.status)) {
      if (result.kind !== "waiver") linked.add(s.id);
      const prior = existing.find(r => r.artifact_ref === result.artifact_ref);
      if (!prior) {
        records.push(appendRecord(ledger, {schema_version:1, task_id:event.task, basis_id:doc.basis_id,
          requirement_id:e.requirement_id, expectation_id:e.id, author:"controller", ...result, summary:`${s.id}: ${result.status}`}));
      } else if (prior.status !== result.status) gaps.push(`CONFLICT:${e.id}`);
    }
    const open = expectationClosure(records, {...doc, expectations:[e]});
    if (open.length) continue;
    if (e.status === "waived") { snapshot.waived++; continue; }
    snapshot.closed++;
    snapshot.covered.push(s.id);
    if (event.action === "before" && (!event.selection?.length || event.selection.some(p =>
      s.id === p || s.automation?.nodeid === p || s.automation?.nodeid?.startsWith(`${p}::`) ||
      s.automation?.nodeid?.startsWith(`${p}/`)))) {
      snapshot.repeat_candidates++;
      if (!s.repeat_reason?.trim() && event.phase !== "stage-regression") gaps.push(`REPEAT_REASON:${s.id}`);
    }
  }
  if (event.action === "pytest") {
    const tests = new Set(event.events.filter(r => r.kind === "report").map(r => r.test_id));
    const mapped = new Set(state.scenarios.filter(s => linked.has(s.id)).map(s => hash(s.automation.nodeid)));
    snapshot.mapped += [...tests].filter(id => mapped.has(id)).length;
    if (mapped.size < tests.size) gaps.push("UNMAPPED_TEST");
  }
  if (event.action === "record_qa_output") {
    for (const o of event.observations ?? []) {
      if (o?.kind === "repeat_avoided" && o.basis_id === doc.basis_id && event.phase === "testing" &&
          snapshot.covered.includes(o.scenario_id) && o.reason?.trim() && event.ref) {
        (snapshot.avoided ??= {})[o.scenario_id] = event.ref;
      }
      if (o?.kind === "pilot_metrics" && o.basis_id === doc.basis_id && event.ref) {
        for (const key of ["manual_minutes","false_expectations","new_gaps","resume_losses"]) {
          if (Number.isFinite(o[key]) && o[key] >= 0) snapshot[key] = o[key];
        }
        snapshot.metrics_ref = event.ref;
      }
      if (!["test","runtime","manual","source"].includes(o?.kind)) continue;
      if (records.some(r => r.artifact_ref === event.ref && r.requirement_id === o.requirement_id &&
          r.expectation_id === `EXP-${o.requirement_id}-${o.scenario_id}` && r.kind === o.kind &&
          r.basis_id === o.basis_id && r.status === o.status)) snapshot.bound_receipts++;
      else gaps.push("UNMAPPED_RECEIPT");
    }
  }
  snapshot.records = records.length;
  snapshot.pending = snapshot.expectations - snapshot.closed - snapshot.waived;
  snapshot.prevented = Object.keys(snapshot.avoided ?? {}).filter(id=>snapshot.covered.includes(id)).length;
  if (event.action === "complete_stage" && snapshot.pending) gaps.push("OPEN_EXPECTATIONS");
}

export function observe(base, event, now = new Date()) {
  const start = Date.now();
  const dir = path.join(base,"grace7-pilot","repeat");
  const config = read(path.join(dir,"config.json"), null);
  if (!config?.enabled || now < new Date(config.from)) return;
  const {task, phase, action} = event;
  if (!/^\d+$/.test(task) || !event.run || !/^[\w-]+$/.test(event.run) ||
      !["context-review","testing","stage-regression","delivery"].includes(phase)) return;
  const file = path.join(dir,`${task}.json`);
  const card = read(file, {task, eligible:false, stages:[]});
  if (phase === "context-review" && action === "start_qa_stage") card.eligible = true;
  const state = read(path.join(base,"slider-qa-task-state",`${task}.json`), null);
  const basis = state?.task?.basis_id;
  const current = String(state?.task?.task_id) === task && /^[a-f0-9]{64}$/.test(basis);
  const key = current ? basis : null;
  let snap = card.stages.find(s => s.phase === phase && s.basis === key && s.run === event.run);
  if (!snap) {
    snap = {phase, basis:key, run:event.run, started:now.toISOString(), gaps:[], tests:0, mapped:0,
      repeat_candidates:0, pilot_ms:0, runtime_ms:0, launches:0, receipts:0, bound_receipts:0};
    card.stages.push(snap);
  }
  snap.updated = now.toISOString();
  snap.last = action;
  if (action === "complete_stage") snap.completed = true;
  if (action === "stop_stage") snap.stopped = true;
  if (event.runtime_ms != null) snap.runtime_ms += event.runtime_ms;
  if (action === "before") snap.launches++;
  if (action === "pytest") snap.tests += new Set(event.events.filter(r=>r.kind==="report").map(r=>r.test_id)).size;
  if (action === "record_qa_output") snap.receipts += (event.observations ?? []).filter(o =>
    ["test","runtime","manual","source"].includes(o?.kind)).length;
  if (phase === "testing" || phase === "stage-regression") {
    snap.gaps = [];
    if (event.obligation === "verdict") snap.product_status = event.status;
    if (action === "start_qa_stage") {
      save(file, card);
      return snap;
    }
    snap.closed = snap.pending = snap.expectations = null;
    snap.covered = [];
    if (!current) snap.gaps.push("MISSING_CURRENT_STATE");
    else if (["pytest","before"].includes(action) && (!event.sha || !event.tests_sha)) snap.gaps.push("MISSING_SHA");
    else if (action === "pytest" && !snap.executions?.includes(event.execution_id)) snap.gaps.push("UNBOUND_EXECUTION");
    else if (event.sha && event.sha !== state.task.product_source_sha) snap.gaps.push("CANDIDATE_MISMATCH");
    else if (event.tests_sha && event.tests_sha !== state.task.autotests_sha) snap.gaps.push("TESTS_SHA_MISMATCH");
    else {
      if (action === "before" && event.execution_id) (snap.executions ??= []).push(event.execution_id);
      try { reconcile(base, state, event, snap); }
      catch { snap.gaps.push("RECONCILE_ERROR"); }
    }
    if (action === "before" && snap.launches === 1) snap.prechecked = Boolean(snap.expectations &&
      snap.gaps.every(g => g.startsWith("CHECK_DUPLICATE:")));
    if (action === "record_qa_output" && event.obligation === "test-design" && !snap.launches)
      snap.design_checked = Boolean(snap.expectations && !snap.gaps.length);
    if (snap.receipts > 0 && !snap.launches && snap.prechecked == null) snap.prechecked = snap.design_checked === true;
    if (snap.receipts > snap.bound_receipts) snap.gaps.push("UNMAPPED_RECEIPT");
    if (snap.product_status === "PASS" && snap.pending !== 0) snap.gaps.push("PASS_WITH_OPEN_EXPECTATIONS");
    if (action === "complete_stage") snap.final_slice = true;
    snap.observed_gaps = [...new Set([...(snap.observed_gaps ?? []), ...snap.gaps])];
  }
  snap.pilot_ms += Date.now() - start;
  save(file, card);
  return snap;
}

async function daily() {
  const dir = path.join(root,"grace7-pilot","repeat");
  const cards = fs.readdirSync(dir).filter(n => /^\d+\.json$/.test(n)).map(n => read(path.join(dir,n)));
  const {buildReport} = await import("./agent-telemetry-viewer.mjs");
  const {default:core} = await import("./lib/agent-telemetry.cjs");
  const {report, health, snapshot_at} = buildReport(core.DEFAULT_STATE, 1);
  const {status, process, oracle, classes} = report.metrics;
  const eligible = cards.filter(c=>c.eligible);
  const full = eligible.filter(c=>c.stages.some(s=>s.phase==="context-review" && s.completed) &&
    c.stages.some(s=>s.phase==="testing" && s.final_slice && s.prechecked && s.records && s.pending != null));
  const data = {snapshot_at, window:report.window, events:report.event_count, health, status,
    eligible:eligible.length, full:full.map(c=>c.task),
    rates:process.tool_error_rate_by_phase, groups:oracle.groups,
    labels:Object.fromEntries(Object.entries(classes).map(([k,v]) => [k,v.n])), cards};
  const day = new Date(Date.now()+7*3600000).toISOString().slice(0,10);
  save(path.join(dir,`daily-${day}.json`), data);
  console.log(JSON.stringify({snapshot_at, status, eligible:cards.filter(c=>c.eligible).length, observed:cards.length}));
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  const [, , command, task, phase] = process.argv;
  if (command === "enable" || command === "disable") {
    save(path.join(root,"grace7-pilot/repeat/config.json"), {enabled:command === "enable", from:"2026-12-21T00:00:00+07:00"});
  } else if (command === "daily") await daily();
  else if (["event","sync","before"].includes(command)) {
    const event = command === "event" ? JSON.parse(fs.readFileSync(0,"utf8")) :
      {task, phase, action:command, run:process.argv[5], selection:process.argv.slice(6)};
    if (command === "before") {
      if (!/^\d+$/.test(task)) throw new Error("Нужен ID");
      const source = read(path.join(root,"slider-qa-task-state",`${task}.json`), null)?.task;
      event.sha = source?.product_source_sha;
      event.tests_sha = source?.autotests_sha;
    }
    const result = observe(root, event);
    if (result) console.log(JSON.stringify(result));
  } else throw new Error("Нужна команда enable | daily | sync <ID> <phase> <run> | event");
}
