import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import test from "node:test";
import {
  buildMap,
  renderHtml,
  REQUIRED_CORE_FLOWS,
  REQUIRED_CORE_NODES,
  REQUIRED_CORE_SKILLS,
} from "../generate-agent-flow-codemap.mjs";

// Уникальные receipts связывают critical nodes с этим исполняемым контрактом.
const NODE_TEST_RECEIPTS = new Set([
  "node:governance",
  "node:execution-policy",
  "node:skills-manifest",
  "node:skill-router",
  "node:graphify-first",
  "node:intake-channels",
  "node:full-cycle-prompt",
  "node:context-engineering",
  "node:slider-qa-loop",
  "node:scope-orchestration",
  "node:qa-run-preparation",
  "node:task-state-contract",
  "node:state-validator",
  "node:completion-validator",
  "node:agent-layer-gate",
  "node:deployment-gate",
  "node:test-design",
  "node:aggregate-run",
  "node:product-verdict",
  "node:approval-gate",
  "node:git-delivery",
  "node:docs-publication",
  "node:artifact-cleanup",
  "node:knowledge-promotion",
]);

test("schema v2 содержит обязательный control-plane без structural gaps", () => {
  const map = buildMap();
  assert.equal(map.schema_version, 2);
  assert.equal(map.gaps.length, 0, JSON.stringify(map.gaps, null, 2));
  assert.deepEqual(new Set(REQUIRED_CORE_NODES), new Set(map.coverage_contract.required_node_ids));
  assert.deepEqual(new Set(REQUIRED_CORE_FLOWS), new Set(map.coverage_contract.required_flow_ids));
  assert.deepEqual(new Set(REQUIRED_CORE_SKILLS), new Set(map.coverage_contract.required_skill_ids));
});

test("каждый flow состоит из типизированных стадий и доказанных переходов", () => {
  const map = buildMap();
  for (const flow of map.flows) {
    assert.ok(flow.stages.length > 1, flow.id);
    assert.ok(flow.transitions.length >= flow.stages.length - 1, flow.id);
    assert.ok(flow.stages.every((stage) => ["sequence", "gate", "one_of", "optional"].includes(stage.kind)));
    assert.ok(flow.transitions.every((transition) => transition.evidence?.path && transition.evidence?.locator));
  }
  const testing = map.flows.find((flow) => flow.id === "testing");
  assert.deepEqual(testing.stages.find((stage) => stage.kind === "one_of").nodes, ["api-testing", "ui-testing"]);
  assert.equal(testing.stages.find((stage) => stage.node === "browser-evidence").kind, "optional");
});

test("каждый skill primary flow имеет синхронное discovery-зеркало и routing", () => {
  const map = buildMap();
  const skills = map.nodes.filter((node) => node.type === "skill");
  assert.ok(skills.every((node) => node.mirror && node.dependencies));
  assert.ok(map.inventory.skills.details.every((skill) => Array.isArray(skill.routes)));
  for (const name of REQUIRED_CORE_SKILLS) {
    const detail = map.inventory.skills.details.find((skill) => skill.name === name);
    assert.ok(detail?.primary_flow, name);
    assert.ok(detail.routes.length > 0 || detail.explicit_invocation_required === true || name === "slider-ui-testing", name);
  }
});

test("critical nodes имеют отдельное test evidence и входят в flow", () => {
  const map = buildMap();
  const used = new Set(map.flows.flatMap((flow) => flow.stages.flatMap((stage) => stage.nodes || [stage.node])));
  for (const node of map.nodes.filter((item) => item.critical)) {
    assert.ok(NODE_TEST_RECEIPTS.has(`node:${node.id}`), node.id);
    assert.equal(node.test_evidence?.locator, `node:${node.id}`);
    assert.ok(used.has(node.id), node.id);
  }
});

test("активные batch-документы входят в fingerprint специализированной карты", () => {
  const map = buildMap();
  assert.ok(map.fingerprints["agents/slider-ai-qa/README.md"]);
  assert.ok(map.fingerprints["agents/slider-ai-qa/prompts/qa-supervisor.md"]);
  assert.ok(map.fingerprints["configs/prompt-flow-registry.json"]);
});

test("реестр включает каждый prompt и все специализированные flow", () => {
  const map = buildMap();
  const registry = JSON.parse(fs.readFileSync("configs/prompt-flow-registry.json", "utf8"));
  assert.deepEqual(map.inventory.prompts.map(prompt => prompt.id).sort(), registry.prompts.map(prompt => prompt.id).sort());
  const active = map.inventory.prompts.filter((prompt) => prompt.status === "active");
  assert.ok(active.every((prompt) => map.prompt_flows.some((flow) => flow.id === prompt.flow_id)));
  for (const expected of ["task-full-cycle", "branch-deploy-testing", "qa-reporting"]) {
    assert.ok(map.coverage_contract.registered_prompt_flow_ids.includes(expected), expected);
  }
});

test("mutation: разрыв prompt transition обнаруживается", () => {
  const promptRegistry = JSON.parse(fs.readFileSync("configs/prompt-flow-registry.json", "utf8"));
  promptRegistry.prompts.find((entry) => entry.id === "full-test-scenario-run").next_prompt = "missing-triage";
  const map = buildMap({promptRegistry});
  assert.ok(map.gaps.some((gap) => gap.code === "BROKEN_PROMPT_TRANSITION"));
});

test("HTML содержит интерактивный граф и типизированные стадии", () => {
  const html = renderHtml(buildMap());
  assert.match(html, /id="graph"/);
  assert.match(html, /data-node=/);
  assert.match(html, /one_of/);
  assert.match(html, /Test evidence:/);
  assert.match(html, /incoming=graphEdges\.filter/);
});

test("mutation: удаление обязательного узла обнаруживается", () => {
  const source = JSON.parse(fs.readFileSync("configs/agent-flow-codemap.json", "utf8"));
  source.nodes = source.nodes.filter((node) => node.id !== "test-design");
  const map = buildMap({source});
  assert.ok(map.gaps.some((gap) => gap.code === "MISSING_REQUIRED_NODE" && gap.owner === "test-design"));
});

test("mutation: разрыв перехода flow обнаруживается", () => {
  const source = JSON.parse(fs.readFileSync("configs/agent-flow-codemap.json", "utf8"));
  const testing = source.flows.find((flow) => flow.id === "testing");
  testing.transitions = testing.transitions.filter((item) => !(item.from === "deployment-gate" && item.to === "scope-orchestration"));
  const map = buildMap({source});
  assert.ok(map.gaps.some((gap) => gap.code === "UNPROVEN_FLOW_BOUNDARY" && gap.owner === "testing"));
});

test("mutation: неоднозначный locator обнаруживается", () => {
  const source = JSON.parse(fs.readFileSync("configs/agent-flow-codemap.json", "utf8"));
  source.nodes.find((node) => node.id === "skill-router").locator = "context-engineering";
  const map = buildMap({source});
  assert.ok(map.gaps.some((gap) => gap.code === "NON_UNIQUE_EVIDENCE_LOCATOR" && gap.owner === "skill-router"));
});

test("SLIDER_AUTOTESTS_CANONICAL_PATH подменяет sibling-каталог autotests", () => {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "agent-flow-autotests-"));
  const evidence = path.join(tmp, "framework_tests", "test_qa_fixture_registry.py");
  fs.mkdirSync(path.dirname(evidence), { recursive: true });
  fs.writeFileSync(evidence, "# fixture-registry evidence\n");
  const previous = process.env.SLIDER_AUTOTESTS_CANONICAL_PATH;
  process.env.SLIDER_AUTOTESTS_CANONICAL_PATH = tmp;
  try {
    const map = buildMap();
    assert.ok(
      !map.gaps.some((gap) => gap.code === "MISSING_EVIDENCE_FILE" && gap.path.includes("slider-autotests")),
      JSON.stringify(map.gaps, null, 2),
    );
  } finally {
    if (previous === undefined) delete process.env.SLIDER_AUTOTESTS_CANONICAL_PATH;
    else process.env.SLIDER_AUTOTESTS_CANONICAL_PATH = previous;
    fs.rmSync(tmp, { recursive: true, force: true });
  }
});

test("mutation: обязательный skill без route обнаруживается", () => {
  const router = JSON.parse(fs.readFileSync("configs/codex-skill-router.directions.json", "utf8"));
  router.directions = router.directions.map((direction) => ({
    ...direction,
    skills: direction.skills.filter((item) => item.skill !== "slider-qa-loop"),
  }));
  const map = buildMap({skillRouter: router});
  assert.ok(map.gaps.some((gap) => gap.code === "REQUIRED_SKILL_WITHOUT_ROUTE" && gap.owner === "slider-qa-loop"));
});
