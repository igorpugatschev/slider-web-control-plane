import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { execFileSync } from "node:child_process";
import { pathToFileURL } from "node:url";
import test from "node:test";
import { buildDocgraph, renderDocgraph } from "../generate-agent-docgraph.mjs";

test("до staging карта учитывает новые документы и удаление принятых сообщений", () => {
  const temporary = fs.mkdtempSync(path.join(os.tmpdir(), "slider-docgraph-"));
  try {
    fs.mkdirSync(path.join(temporary, "scripts"));
    fs.mkdirSync(path.join(temporary, "configs"));
    fs.copyFileSync(new URL("../generate-agent-docgraph.mjs", import.meta.url), path.join(temporary, "scripts/generate-agent-docgraph.mjs"));
    fs.writeFileSync(path.join(temporary, "configs/prompt-flow-registry.json"), JSON.stringify({ prompts: [] }));
    execFileSync("git", ["init", "--quiet", temporary]);
    fs.writeFileSync(path.join(temporary, "accepted.md"), "Принятый отчёт\n");
    execFileSync("git", ["add", "accepted.md"], { cwd: temporary });
    fs.unlinkSync(path.join(temporary, "accepted.md"));
    fs.writeFileSync(path.join(temporary, "new-report.md"), "Новый отчёт\n");
    fs.writeFileSync(path.join(temporary, ".gitignore"), "private.md\n");
    fs.writeFileSync(path.join(temporary, "private.md"), "Локальный артефакт\n");
    const moduleUrl = pathToFileURL(path.join(temporary, "scripts/generate-agent-docgraph.mjs")).href;
    const output = execFileSync(process.execPath, ["--input-type=module", "-e",
      `const module = await import(${JSON.stringify(moduleUrl)}); process.stdout.write(JSON.stringify(module.buildDocgraph().nodes.map(node => node.id)));`,
    ], { encoding: "utf8" });
    assert.deepEqual(JSON.parse(output), ["new-report.md"]);
  } finally {
    fs.rmSync(temporary, { recursive: true, force: true });
  }
});

test("docgraph извлекает tracked Markdown без битых ссылок", () => {
  const map = buildDocgraph();
  assert.equal(map.broken.length, 0, JSON.stringify(map.broken.slice(0, 10), null, 2));
  assert.ok(map.stats.documents > 20);
  assert.ok(map.stats.edges > 20);
  assert.ok(map.edges.some((edge) => edge.kind === "mentions-skill"));
  assert.ok(map.edges.some((edge) => edge.kind === "link"));
  assert.ok(map.edges.some((edge) => edge.from.endsWith("load-performance-run.md")
    && edge.to.endsWith("load-performance-failure-triage.md")));
  assert.ok(map.edges.some((edge) => edge.kind === "registry-next"
    && edge.to.endsWith("test-run-failure-triage.md")));
  assert.deepEqual(map.unreachable_required_prompts, []);
  const registry = JSON.parse(fs.readFileSync("configs/prompt-flow-registry.json", "utf8"));
  assert.equal(map.prompt_registry.prompts, registry.prompts.length);
});

test("HTML экранирует данные карты", () => {
  const html = renderDocgraph({
    title: "<script>", stats: { documents: 1, nodes: 1, edges: 1, broken: 0 }, broken: [],
    edges: [{ from: "a<script>.md", to: "b.md", kind: "link", line: 1 }],
  });
  assert.doesNotMatch(html, /<script>.*<script>/);
  assert.match(html, /&lt;script&gt;/);
});
