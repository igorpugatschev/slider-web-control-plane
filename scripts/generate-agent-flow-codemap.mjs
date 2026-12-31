#!/usr/bin/env node
import crypto from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import { execFileSync } from "node:child_process";
import { fileURLToPath } from "node:url";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const MANIFEST = path.join(ROOT, "configs", "agent-flow-codemap.json");
const PROMPT_REGISTRY = path.join(ROOT, "configs", "prompt-flow-registry.json");
const OUTPUT_DIR = path.join(ROOT, "docs", "agent-flow-codemap");
const JSON_PATH = path.join(OUTPUT_DIR, "agent-flow-codemap.json");
const HTML_PATH = path.join(OUTPUT_DIR, "agent-flow-codemap.html");
const LOCK_PATH = path.join(OUTPUT_DIR, "agent-flow-codemap.lock");
const sha256 = (value) => crypto.createHash("sha256").update(value).digest("hex");
export const REQUIRED_CORE_NODES = [
  "governance", "execution-policy", "skills-manifest", "skill-router",
  "graphify-first", "context-engineering", "intake-channels",
  "full-cycle-prompt", "slider-qa-loop", "scope-orchestration",
  "deployment-gate", "qa-run-preparation", "test-design", "aggregate-run",
  "product-verdict", "approval-gate", "completion-validator", "git-delivery",
  "docs-publication", "artifact-cleanup", "task-state-contract",
  "state-validator", "knowledge-promotion", "agent-layer-gate",
];
export const REQUIRED_CORE_FLOWS = [
  "client-initialization", "context-review", "testing",
  "acceptance-delivery", "process-improvement",
];
export const REQUIRED_CORE_SKILLS = [
  "graphify-first", "context-engineering", "slider-qa-loop",
  "slider-test-design", "slider-api-testing", "slider-ui-testing",
  "qa-task-completion-validator", "skill-review-loop",
];

const AUTOTESTS_PREFIX = "../slider-autotests/";

function autotestsCandidates(value) {
  const suffix = value.slice(AUTOTESTS_PREFIX.length);
  const candidates = [];
  if (process.env.SLIDER_AUTOTESTS_CANONICAL_PATH) {
    candidates.push(path.join(process.env.SLIDER_AUTOTESTS_CANONICAL_PATH, suffix));
  }
  candidates.push(path.join(ROOT, value));
  try {
    const commonDir = execFileSync(
      "git", ["rev-parse", "--path-format=absolute", "--git-common-dir"],
      { cwd: ROOT, encoding: "utf8" },
    ).trim();
    candidates.push(path.join(path.dirname(path.dirname(commonDir)), "slider-autotests", suffix));
  } catch {
    // git недоступен: остаются env и sibling-путь текущего checkout.
  }
  return candidates;
}

function resolvePath(value) {
  if (path.isAbsolute(value)) return value;
  if (value.startsWith(AUTOTESTS_PREFIX)) {
    const candidates = autotestsCandidates(value);
    return candidates.find((candidate) => fs.existsSync(candidate)) ?? candidates[0];
  }
  return path.join(ROOT, value);
}

// Skill детализируется через references/, и locator шага может находиться там.
// Сначала ищем в SKILL.md, чтобы skeleton и подробности не давали ложный дубль.
function countOccurrences(text, locator) {
  return text.split(locator).length - 1;
}

function locatorCount(absolute, locator) {
  const direct = countOccurrences(fs.readFileSync(absolute, "utf8"), locator);
  if (direct > 0 || path.basename(absolute) !== "SKILL.md") return direct;
  const referencesRoot = path.join(path.dirname(absolute), "references");
  if (!fs.existsSync(referencesRoot)) return 0;
  let count = 0;
  const entries = fs.readdirSync(referencesRoot, { withFileTypes: true })
    .sort((left, right) => left.name.localeCompare(right.name));
  for (const entry of entries) {
    if (entry.isFile() && entry.name.endsWith(".md")) {
      count += countOccurrences(
        fs.readFileSync(path.join(referencesRoot, entry.name), "utf8"),
        locator,
      );
    }
  }
  return count;
}

function validateEvidence(item, gaps, owner) {
  const absolute = resolvePath(item.path);
  if (!fs.existsSync(absolute)) {
    gaps.push({ code: "MISSING_EVIDENCE_FILE", owner, path: item.path });
    return;
  }
  if (item.locator) {
    const count = locatorCount(absolute, item.locator);
    if (count === 0) gaps.push({ code: "MISSING_EVIDENCE_LOCATOR", owner, path: item.path, locator: item.locator });
    if (count > 1) gaps.push({ code: "NON_UNIQUE_EVIDENCE_LOCATOR", owner, path: item.path, locator: item.locator, count });
  }
}

function stageNodes(stage) {
  if (typeof stage === "string") return [stage];
  if (stage.node) return [stage.node];
  return stage.nodes || [];
}

export function buildMap(overrides = {}) {
  const source = structuredClone(overrides.source || JSON.parse(fs.readFileSync(MANIFEST, "utf8")));
  const promptRegistry = structuredClone(overrides.promptRegistry || JSON.parse(fs.readFileSync(PROMPT_REGISTRY, "utf8")));
  const skillsManifest = JSON.parse(fs.readFileSync(path.join(ROOT, "configs", "skills-manifest.json"), "utf8"));
  const skillRouter = structuredClone(overrides.skillRouter || JSON.parse(fs.readFileSync(path.join(ROOT, "configs", "codex-skill-router.directions.json"), "utf8")));
  const declaredSkills = new Map(skillsManifest.skills.map((skill) => [skill.name, skill]));
  const gaps = [];
  const ids = new Set();
  if (source.schema_version !== 2) gaps.push({ code: "UNSUPPORTED_SCHEMA_VERSION", owner: source.schema_version });

  const promptIds = new Set(promptRegistry.prompts.map((entry) => entry.id));
  const promptFlows = [...new Set(promptRegistry.prompts
    .filter((entry) => entry.status === "active")
    .map((entry) => entry.flow_id))].sort().map((flowId) => ({
      id: flowId,
      prompts: promptRegistry.prompts.filter((entry) => entry.flow_id === flowId).map((entry) => ({
        id: entry.id,
        path: entry.path,
        status: entry.status,
        mode: entry.mode,
        state_contract: entry.state_contract,
        approval_contract: entry.approval_contract,
        next_prompt: entry.next_prompt,
      })),
    }));
  for (const entry of promptRegistry.prompts) {
    if (entry.next_prompt && !promptIds.has(entry.next_prompt)) gaps.push({ code: "BROKEN_PROMPT_TRANSITION", owner: entry.id, target: entry.next_prompt });
    if (entry.status === "active" && !entry.flow_id) gaps.push({ code: "ACTIVE_PROMPT_WITHOUT_FLOW", owner: entry.id });
  }

  for (const node of source.nodes) {
    if (ids.has(node.id)) gaps.push({ code: "DUPLICATE_NODE", owner: node.id });
    ids.add(node.id);
    validateEvidence(node, gaps, node.id);
    for (const test of node.tests || []) validateEvidence({ path: test }, gaps, node.id);
    if (node.critical && !(node.tests || []).length) gaps.push({ code: "CRITICAL_NODE_WITHOUT_TEST", owner: node.id });
    if (node.critical && !node.test_evidence) gaps.push({ code: "CRITICAL_NODE_WITHOUT_TEST_EVIDENCE", owner: node.id });
    if (node.test_evidence) validateEvidence(node.test_evidence, gaps, `${node.id}:test`);
    if (node.skill) {
      if (!declaredSkills.has(node.skill)) gaps.push({ code: "SKILL_NOT_IN_MANIFEST", owner: node.id, skill: node.skill });
      const mirror = path.join(ROOT, ".agents", "skills", node.skill, "SKILL.md");
      if (!fs.existsSync(mirror)) {
        gaps.push({ code: "MISSING_SKILL_MIRROR", owner: node.id, skill: node.skill });
      } else if (fs.readFileSync(resolvePath(node.path)).compare(fs.readFileSync(mirror)) !== 0) {
        gaps.push({ code: "SKILL_MIRROR_DRIFT", owner: node.id, skill: node.skill });
      }
      node.dependencies = declaredSkills.get(node.skill) || null;
      node.mirror = `.agents/skills/${node.skill}/SKILL.md`;
    }
  }

  for (const edge of source.edges) {
    if (!ids.has(edge.from) || !ids.has(edge.to)) gaps.push({ code: "BROKEN_EDGE", owner: `${edge.from}->${edge.to}` });
    validateEvidence(edge.evidence, gaps, `${edge.from}->${edge.to}`);
  }
  const edgeKeys = new Set();
  for (const edge of source.edges) {
    const key = `${edge.from}->${edge.to}:${edge.type}`;
    if (edgeKeys.has(key)) gaps.push({ code: "DUPLICATE_EDGE", owner: key });
    edgeKeys.add(key);
  }
  const usedInFlows = new Set();
  const flowIdsSeen = new Set();
  for (const flow of source.flows) {
    if (flowIdsSeen.has(flow.id)) gaps.push({ code: "DUPLICATE_FLOW", owner: flow.id });
    flowIdsSeen.add(flow.id);
    const stages = flow.stages || [];
    for (const stage of stages) {
      if (!stage.kind || !["sequence", "gate", "one_of", "optional"].includes(stage.kind)) {
        gaps.push({ code: "INVALID_FLOW_STAGE_KIND", owner: flow.id, stage });
      }
      for (const step of stageNodes(stage)) {
        usedInFlows.add(step);
        if (!ids.has(step)) gaps.push({ code: "BROKEN_FLOW_STEP", owner: flow.id, step });
      }
      if (stage.kind === "one_of" && stageNodes(stage).length < 2) gaps.push({ code: "INVALID_ONE_OF_STAGE", owner: flow.id, stage });
      if (["one_of", "optional", "gate"].includes(stage.kind) && !stage.condition) gaps.push({ code: "FLOW_STAGE_WITHOUT_CONDITION", owner: flow.id, stage });
    }
    const transitions = flow.transitions || [];
    const transitionPairs = new Set();
    for (const transition of transitions) {
      if (!ids.has(transition.from) || !ids.has(transition.to)) gaps.push({ code: "BROKEN_FLOW_TRANSITION", owner: flow.id, transition });
      const pair = `${transition.from}->${transition.to}`;
      if (transitionPairs.has(pair)) gaps.push({ code: "DUPLICATE_FLOW_TRANSITION", owner: flow.id, pair });
      transitionPairs.add(pair);
      validateEvidence(transition.evidence, gaps, `${flow.id}:${pair}`);
    }
    for (let index = 0; index < stages.length - 1; index += 1) {
      const left = stageNodes(stages[index]);
      const right = stageNodes(stages[index + 1]);
      const coversBoundary = transitions.some((transition) => left.includes(transition.from) && right.includes(transition.to));
      if (!coversBoundary) gaps.push({ code: "UNPROVEN_FLOW_BOUNDARY", owner: flow.id, from: left, to: right });
      for (const node of [...left, ...right]) {
        const participates = transitions.some((transition) => transition.from === node || transition.to === node);
        if (!participates) gaps.push({ code: "UNPROVEN_FLOW_NODE", owner: flow.id, node });
      }
    }
  }
  for (const node of source.nodes) {
    const connected = source.edges.some((edge) => edge.from === node.id || edge.to === node.id);
    if (!usedInFlows.has(node.id) && !connected) gaps.push({ code: "ORPHAN_NODE", owner: node.id });
    if (node.critical && !usedInFlows.has(node.id)) gaps.push({ code: "CRITICAL_NODE_NOT_IN_FLOW", owner: node.id });
  }

  const flowIds = new Set(source.flows.map((flow) => flow.id));
  const mappedSkills = new Set(source.nodes.flatMap((node) => node.skill ? [node.skill] : []));
  const coverage = source.coverage_contract || {};
  for (const id of REQUIRED_CORE_NODES) {
    if (!ids.has(id)) gaps.push({ code: "MISSING_REQUIRED_NODE", owner: id });
  }
  for (const id of REQUIRED_CORE_FLOWS) {
    if (!flowIds.has(id)) gaps.push({ code: "MISSING_REQUIRED_FLOW", owner: id });
  }
  for (const skill of REQUIRED_CORE_SKILLS) {
    if (!mappedSkills.has(skill)) gaps.push({ code: "MISSING_REQUIRED_SKILL_NODE", owner: skill });
  }
  const routesBySkill = new Map();
  for (const item of skillRouter.always || []) routesBySkill.set(item.skill, [{ direction: "always", reason: item.reason }]);
  for (const direction of skillRouter.directions || []) {
    for (const item of direction.skills || []) {
      const routes = routesBySkill.get(item.skill) || [];
      routes.push({ direction: direction.id, reason: item.reason });
      routesBySkill.set(item.skill, routes);
    }
  }
  for (const skill of REQUIRED_CORE_SKILLS) {
    // Явные по вызову навыки остаются core, но не должны появляться в автоподсказках роутера.
    if (declaredSkills.get(skill)?.explicit_invocation_required === true) continue;
    if (!(routesBySkill.get(skill) || []).length) gaps.push({ code: "REQUIRED_SKILL_WITHOUT_ROUTE", owner: skill });
  }
  const skillInventory = {
    declared: [...declaredSkills.keys()].sort(),
    mapped: [...mappedSkills].sort(),
    specialized_unmapped: [...declaredSkills.keys()].filter((name) => !mappedSkills.has(name)).sort(),
    details: [...declaredSkills.values()].map((skill) => ({
      ...skill,
      primary_flow: mappedSkills.has(skill.name),
      routes: routesBySkill.get(skill.name) || [],
    })).sort((a, b) => a.name.localeCompare(b.name)),
  };

  const evidencePaths = new Set([
    "configs/agent-flow-codemap.json",
    "configs/prompt-flow-registry.json",
    "configs/skills-manifest.json",
    "scripts/generate-agent-flow-codemap.mjs",
    "scripts/check-agent-flow-codemap.mjs",
    "scripts/tests/test-agent-flow-codemap.mjs",
    "docs/agent-flow-codemap/README.md",
    "agents/slider-ai-qa/README.md",
    "agents/slider-ai-qa/prompts/qa-supervisor.md",
  ]);
  for (const node of source.nodes) {
    evidencePaths.add(node.path);
    for (const test of node.tests || []) evidencePaths.add(test);
    if (node.mirror) evidencePaths.add(node.mirror);
  }
  for (const edge of source.edges) evidencePaths.add(edge.evidence.path);
  for (const flow of source.flows) for (const transition of flow.transitions || []) evidencePaths.add(transition.evidence.path);
  for (const prompt of promptRegistry.prompts) evidencePaths.add(prompt.path);
  const fingerprints = {};
  for (const file of [...evidencePaths].sort()) {
    const absolute = resolvePath(file);
    if (fs.existsSync(absolute)) fingerprints[file] = sha256(fs.readFileSync(absolute));
  }
  const sourceDigest = sha256(JSON.stringify(fingerprints));
  const coverageContract = {
    ...coverage,
    required_node_ids: REQUIRED_CORE_NODES,
    required_flow_ids: REQUIRED_CORE_FLOWS,
    required_skill_ids: REQUIRED_CORE_SKILLS,
    registered_prompt_flow_ids: promptFlows.map((flow) => flow.id),
  };
  return { ...source, coverage_contract: coverageContract, generated_at: new Date().toISOString(), source_digest: sourceDigest, gaps, inventory: { skills: skillInventory, prompts: promptRegistry.prompts }, prompt_flows: promptFlows, fingerprints };
}

export function renderHtml(map) {
  const data = JSON.stringify(map).replaceAll("<", "\\u003c");
  return `<!doctype html><html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>${map.title}</title><style>
body{font:14px system-ui;margin:0;background:#0f172a;color:#e2e8f0}header{padding:20px 28px;background:#111827;position:sticky;top:0;z-index:1}main{padding:24px;display:grid;gap:22px}.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:12px}.card,section{background:#1e293b;border:1px solid #334155;border-radius:10px;padding:14px}.type{color:#93c5fd}.ok{color:#86efac}.bad{color:#fca5a5}.flow{display:flex;gap:8px;overflow:auto;align-items:center}.step{white-space:nowrap;background:#334155;padding:7px 10px;border-radius:8px}select,input{padding:7px;background:#0f172a;color:#fff;border:1px solid #64748b}a{color:#93c5fd}code{color:#fcd34d}small{color:#94a3b8}.meta{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:8px}.metric{background:#0f172a;padding:10px;border-radius:8px}table{width:100%;border-collapse:collapse}th,td{text-align:left;padding:7px;border-bottom:1px solid #334155;vertical-align:top}#graph{overflow:auto;background:#0f172a;border-radius:8px}.gedge{stroke:#475569;stroke-width:1.5}.gnode rect{fill:#334155;stroke:#64748b;stroke-width:1.5;cursor:pointer}.gnode:hover rect{stroke:#fcd34d}.gnode text{fill:#e2e8f0;font-size:11px;pointer-events:none}.gnode.critical rect{stroke:#f59e0b}.selected{margin-top:10px;padding:10px;background:#0f172a;border-radius:8px}</style></head><body><header><h1>${map.title}</h1><div>${map.scope}</div><label>Тип узла: <select id="filter"><option value="">все</option>${[...new Set(map.nodes.map(n=>n.type))].map(t=>`<option>${t}</option>`).join("")}</select></label> <label>Поиск: <input id="search" type="search" placeholder="узел, путь, locator"></label></header><main><section><h2>Покрытие карты</h2><div class="meta" id="inventory"></div></section><section><h2>Пробелы <span class="${map.gaps.length ? "bad" : "ok"}">${map.gaps.length}</span></h2><div id="gaps"></div></section><section><h2>Интерактивный граф</h2><div id="graph"></div><div id="selected" class="selected">Выберите узел, чтобы увидеть связи, flows и evidence.</div></section><section><h2>Узлы</h2><div class="cards" id="nodes"></div></section><section><h2>Настройки всех навыков</h2><div id="skills"></div></section><section><h2>Основные флоу</h2><div id="flows"></div></section><section><h2>Prompt-флоу</h2><div id="prompt-flows"></div></section><section><h2>Связи</h2><div id="edges"></div></section></main><script id="map" type="application/json">${data}</script><script>
const m=JSON.parse(document.getElementById('map').textContent), esc=s=>String(s).replace(/[&<>]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;'}[c]));
function drawNodes(){const f=document.getElementById('filter').value,q=document.getElementById('search').value.toLowerCase();document.getElementById('nodes').innerHTML=m.nodes.filter(n=>(!f||n.type===f)&&(!q||JSON.stringify(n).toLowerCase().includes(q))).map(n=>'<div class="card"><b>'+esc(n.label)+'</b><div class="type">'+esc(n.type)+(n.critical?' · critical':'')+'</div><code>'+esc(n.id)+'</code><div><small>'+esc(n.path)+' · '+esc(n.locator||'')+'</small></div><div>tests: '+(n.tests||[]).length+'</div>'+(n.dependencies?'<div>MCP: '+esc((n.dependencies.requires_mcp||[]).join(', ')||'нет')+'</div>':'')+'</div>').join('')};
document.getElementById('filter').onchange=drawNodes;document.getElementById('search').oninput=drawNodes;drawNodes();
const cols=5,w=220,h=92,pad=24,rows=Math.ceil(m.nodes.length/cols),pos=new Map(m.nodes.map((n,i)=>[n.id,{x:pad+(i%cols)*w,y:pad+Math.floor(i/cols)*h}]));
const graphEdges=[...m.edges,...m.flows.flatMap(f=>f.transitions.map(t=>({from:t.from,to:t.to,type:'flow:'+f.id})))];
document.getElementById('graph').innerHTML='<svg viewBox="0 0 '+(cols*w)+' '+(rows*h+pad)+'" width="'+(cols*w)+'" height="'+(rows*h+pad)+'"><defs><marker id="arrow" markerWidth="8" markerHeight="8" refX="7" refY="3" orient="auto"><path d="M0,0 L0,6 L8,3 z" fill="#64748b"/></marker></defs>'+graphEdges.map(e=>{const a=pos.get(e.from),b=pos.get(e.to);return a&&b?'<line class="gedge" x1="'+(a.x+85)+'" y1="'+(a.y+22)+'" x2="'+(b.x+85)+'" y2="'+(b.y+22)+'" marker-end="url(#arrow)"/>':''}).join('')+m.nodes.map(n=>{const p=pos.get(n.id);return '<g class="gnode '+(n.critical?'critical':'')+'" data-node="'+esc(n.id)+'" transform="translate('+p.x+','+p.y+')"><rect width="170" height="46" rx="7"/><text x="8" y="18">'+esc(n.id.slice(0,24))+'</text><text x="8" y="34">'+esc(n.type)+'</text></g>'}).join('')+'</svg>';
for(const el of document.querySelectorAll('[data-node]'))el.onclick=()=>{const id=el.dataset.node,n=m.nodes.find(x=>x.id===id),incoming=graphEdges.filter(e=>e.to===id),outgoing=graphEdges.filter(e=>e.from===id),flows=m.flows.filter(f=>f.stages.some(s=>(s.nodes||[s.node]).includes(id))).map(f=>f.id);document.getElementById('selected').innerHTML='<b>'+esc(n.label)+'</b> <code>'+esc(id)+'</code><div>'+esc(n.path)+' · '+esc(n.locator||'')+'</div><div>Входящие: '+esc(incoming.map(e=>e.from+' ('+e.type+')').join(', ')||'—')+'</div><div>Исходящие: '+esc(outgoing.map(e=>e.to+' ('+e.type+')').join(', ')||'—')+'</div><div>Flows: '+esc(flows.join(', ')||'—')+'</div><div>Test evidence: '+esc(n.test_evidence?n.test_evidence.path+' · '+n.test_evidence.locator:'—')+'</div>'};
const si=m.inventory.skills;document.getElementById('inventory').innerHTML='<div class="metric">Узлы: <b>'+m.nodes.length+'</b></div><div class="metric">Связи: <b>'+m.edges.length+'</b></div><div class="metric">Основные флоу: <b>'+m.flows.length+'</b></div><div class="metric">Prompt-флоу: <b>'+m.prompt_flows.length+'</b></div><div class="metric">Prompts: <b>'+m.inventory.prompts.length+'</b></div><div class="metric">Навыки manifest: <b>'+si.declared.length+'</b></div><div class="metric">Навыки в primary map: <b>'+si.mapped.length+'</b></div><div class="metric">Специализированные вне primary flow: <b>'+si.specialized_unmapped.length+'</b><br><small>'+esc(si.specialized_unmapped.join(', '))+'</small></div>';
document.getElementById('skills').innerHTML='<table><thead><tr><th>Навык</th><th>Режим</th><th>MCP</th><th>Инструменты</th><th>Routing</th><th>Primary flow</th></tr></thead><tbody>'+si.details.map(s=>'<tr><td><code>'+esc(s.name)+'</code></td><td>'+(s.explicit_invocation_required?'явный':'неявный')+'</td><td>'+esc((s.requires_mcp||[]).join(', ')||'—')+'</td><td>'+esc((s.requires_tools||[]).join(', ')||'—')+'</td><td>'+esc((s.routes||[]).map(r=>r.direction).join(', ')||'нет route')+'</td><td>'+(s.primary_flow?'да':'специализированный')+'</td></tr>').join('')+'</tbody></table>';
document.getElementById('gaps').innerHTML=m.gaps.length?m.gaps.map(g=>'<div class="bad">'+esc(g.code)+' · '+esc(g.owner)+'</div>').join(''):'<div class="ok">Структурных пробелов не найдено</div>';
const stageText=s=>s.kind==='one_of'?'один из: '+s.nodes.join(' | '):s.kind==='optional'?'опционально: '+s.node:s.node;
document.getElementById('flows').innerHTML=m.flows.map(f=>'<h3>'+esc(f.label)+'</h3><div class="flow">'+f.stages.map((s,i)=>(i?'→':'')+'<span class="step">'+esc(stageText(s))+'<small> · '+esc(s.kind)+'</small></span>').join('')+'</div><p>'+esc(f.outcome)+'</p>').join('');
document.getElementById('prompt-flows').innerHTML=m.prompt_flows.map(f=>'<h3>'+esc(f.id)+'</h3><div class="flow">'+f.prompts.map((p,i)=>(i?'→':'')+'<span class="step"><code>'+esc(p.id)+'</code><small> · '+esc(p.status)+' · '+esc(p.mode)+'</small></span>').join('')+'</div>').join('');
document.getElementById('edges').innerHTML=m.edges.map(e=>'<div><code>'+esc(e.from)+'</code> → <code>'+esc(e.to)+'</code> <span class="type">'+esc(e.type)+'</span> <small>'+esc(e.evidence.path)+' · '+esc(e.evidence.locator)+'</small></div>').join('');
</script></body></html>`;
}

function comparable(map) {
  const { generated_at: _generatedAt, ...rest } = map;
  return rest;
}

function main() {
  const map = buildMap();
  const transitionCount = map.flows.reduce((sum, flow) => sum + flow.transitions.length, 0);
  if (process.argv.includes("--check")) {
    if (![JSON_PATH, HTML_PATH, LOCK_PATH].every(fs.existsSync)) throw new Error("agent-flow codemap отсутствует");
    const current = JSON.parse(fs.readFileSync(JSON_PATH, "utf8"));
    if (JSON.stringify(comparable(current)) !== JSON.stringify(comparable(map))) throw new Error("AGENT FLOW CODEMAP STALE");
    const embedded = fs.readFileSync(HTML_PATH, "utf8").match(/<script id="map" type="application\/json">([\s\S]*?)<\/script>/);
    if (!embedded || JSON.stringify(JSON.parse(embedded[1])) !== JSON.stringify(current)) throw new Error("agent-flow HTML/JSON drift");
    const lock = JSON.parse(fs.readFileSync(LOCK_PATH, "utf8"));
    if (lock.source_digest !== current.source_digest) throw new Error("agent-flow lock drift");
    if (current.gaps.length) throw new Error(`AGENT FLOW GAPS: ${current.gaps.length}`);
    const currentTransitions = current.flows.reduce((sum, flow) => sum + flow.transitions.length, 0);
    console.log(`AGENT FLOW CODEMAP: PASS nodes=${current.nodes.length} edges=${current.edges.length} transitions=${currentTransitions} core_flows=${current.flows.length} prompt_flows=${current.prompt_flows.length}`);
    return;
  }
  fs.mkdirSync(OUTPUT_DIR, { recursive: true });
  if (fs.existsSync(JSON_PATH) && fs.existsSync(HTML_PATH) && fs.existsSync(LOCK_PATH)) {
    const current = JSON.parse(fs.readFileSync(JSON_PATH, "utf8"));
    const embedded = fs.readFileSync(HTML_PATH, "utf8").match(/<script id="map" type="application\/json">([\s\S]*?)<\/script>/);
    const lock = JSON.parse(fs.readFileSync(LOCK_PATH, "utf8"));
    const sameMap = JSON.stringify(comparable(current)) === JSON.stringify(comparable(map));
    const sameHtml = embedded && JSON.stringify(comparable(JSON.parse(embedded[1]))) === JSON.stringify(comparable(map));
    const sameLock = lock.source_digest === map.source_digest
      && JSON.stringify(lock.fingerprints) === JSON.stringify(map.fingerprints);
    if (sameMap && sameHtml && sameLock) {
      console.log(`AGENT FLOW CODEMAP UNCHANGED: nodes=${map.nodes.length} edges=${map.edges.length} transitions=${transitionCount} core_flows=${map.flows.length} prompt_flows=${map.prompt_flows.length} gaps=${map.gaps.length}`);
      return;
    }
  }
  fs.writeFileSync(JSON_PATH, `${JSON.stringify(map, null, 2)}\n`);
  fs.writeFileSync(HTML_PATH, renderHtml(map));
  fs.writeFileSync(LOCK_PATH, `${JSON.stringify({ source_digest: map.source_digest, fingerprints: map.fingerprints }, null, 2)}\n`);
  console.log(`AGENT FLOW CODEMAP UPDATED: nodes=${map.nodes.length} edges=${map.edges.length} transitions=${transitionCount} core_flows=${map.flows.length} prompt_flows=${map.prompt_flows.length} gaps=${map.gaps.length}`);
}

if (process.argv[1] === fileURLToPath(import.meta.url)) main();
