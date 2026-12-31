import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import test from "node:test";
import { documentGraph, repositoryPaths, sourceSnapshot, assertSourceSnapshot, acquireFileLock, isDirectInvocation, updateRegistryEntry } from "../graphify-workspace.mjs";
import { launchPlan } from "../run-graphify-mcp.mjs";
import { graphifyRoots } from "../lib/graphify-paths.mjs";
import { execFileSync, spawnSync, spawn } from "node:child_process";
import crypto from "node:crypto";
import { fileURLToPath, pathToFileURL } from "node:url";

function sourceFixture(t, name) {
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), "graphify-source-"));
  const root = name ? path.join(directory, name) : directory;
  fs.mkdirSync(root, { recursive: true });
  t.after(() => fs.rmSync(directory, { recursive: true, force: true }));
  fs.writeFileSync(path.join(root, ".gitignore"), "ignored/\n");
  fs.writeFileSync(path.join(root, "source.js"), "export const value = 1;\n");
  const git = args => execFileSync("git", ["-C", root, ...args], { encoding: "utf8", windowsHide: true }).trim();
  git(["init", "-q"]);
  git(["add", "."]);
  git(["-c", "user.name=QA", "-c", "user.email=qa@example.test", "commit", "-qm", "fixture"]);
  const receipt = snapshot => ({ source_sha: snapshot.head, source_fingerprint: snapshot.fingerprint });
  return { root, git, receipt };
}

test("fingerprint ловит повторную правку dirty-файла при неизменных HEAD, status, размере и mtime", t => {
  const { root, git, receipt } = sourceFixture(t);
  const file = path.join(root, "source.js");
  fs.writeFileSync(file, "export const value = 2;\n");
  const before = sourceSnapshot(root);
  const status = git(["status", "--porcelain"]);
  const stamp = fs.statSync(file);
  fs.writeFileSync(file, "export const value = 3;\n");
  fs.utimesSync(file, stamp.atime, stamp.mtime);
  const after = sourceSnapshot(root);
  assert.equal(after.head, before.head);
  assert.equal(git(["status", "--porcelain"]), status);
  assert.equal(fs.statSync(file).size, stamp.size);
  assert.throws(() => assertSourceSnapshot(receipt(before), after), /Содержимое/);
});

test("fingerprint отслеживает добавление, изменение, переименование и удаление untracked-входа", t => {
  const { root, receipt } = sourceFixture(t);
  const file = path.join(root, "новый файл.md");
  const initial = sourceSnapshot(root);
  fs.writeFileSync(file, "# Один\n");
  const added = sourceSnapshot(root);
  assert.throws(() => assertSourceSnapshot(receipt(initial), added), /Содержимое/);
  assert.equal(added.dirty, true);
  fs.writeFileSync(file, "# Два\n");
  const changed = sourceSnapshot(root);
  assert.throws(() => assertSourceSnapshot(receipt(added), changed), /Содержимое/);
  fs.renameSync(file, path.join(root, "переименован.md"));
  const renamed = sourceSnapshot(root);
  assert.throws(() => assertSourceSnapshot(receipt(changed), renamed), /Содержимое/);
  fs.unlinkSync(path.join(root, "переименован.md"));
  assert.deepEqual(sourceSnapshot(root).fingerprint, initial.fingerprint);
  fs.unlinkSync(path.join(root, "source.js"));
  assert.throws(() => assertSourceSnapshot(receipt(initial), sourceSnapshot(root)), /Содержимое/);
});

test("ignored-кэш и git add не делают неизменное содержимое stale", t => {
  const { root, git, receipt } = sourceFixture(t);
  fs.writeFileSync(path.join(root, "source.js"), "export const value = 2;\n");
  const before = sourceSnapshot(root);
  fs.mkdirSync(path.join(root, "ignored"));
  fs.writeFileSync(path.join(root, "ignored/cache.json"), "{}");
  git(["add", "source.js"]);
  assert.doesNotThrow(() => assertSourceSnapshot(receipt(before), sourceSnapshot(root)));
});

test("старый receipt, новый HEAD и изменение параметров extractor не проходят freshness gate", t => {
  const { root, git, receipt } = sourceFixture(t);
  const before = sourceSnapshot(root, { excludes: [] });
  assert.throws(() => assertSourceSnapshot({ source_sha: before.head }, before), /однократный/);
  assert.throws(() => assertSourceSnapshot(receipt(before), sourceSnapshot(root, { excludes: ["vendor/**"] })), /Содержимое/);
  git(["-c", "user.name=QA", "-c", "user.email=qa@example.test", "commit", "--allow-empty", "-qm", "new head"]);
  assert.throws(() => assertSourceSnapshot(receipt(before), sourceSnapshot(root)), /SHA/);
});

test("CLI отклоняет drift и старый receipt, а при обновлении extractor не наследует старый кэш", async t => {
  const { root, receipt } = sourceFixture(t);
  const control = fs.mkdtempSync(path.join(os.tmpdir(), "graphify-control-"));
  t.after(() => fs.rmSync(control, { recursive: true, force: true }));
  fs.mkdirSync(path.join(control, "scripts"));
  fs.mkdirSync(path.join(control, "scripts/lib"));
  fs.copyFileSync(new URL("../lib/graphify-paths.mjs", import.meta.url), path.join(control, "scripts/lib/graphify-paths.mjs"));
  for (const file of ["qa-task-evidence.mjs", "qa-batch.mjs"]) {
    fs.copyFileSync(new URL(`../lib/${file}`, import.meta.url), path.join(control, "scripts/lib", file));
  }
  fs.mkdirSync(path.join(control, "configs/mcp"), { recursive: true });
  for (const name of ["graphify-workspace.mjs", "run-graphify-mcp.mjs", "graphify_extract.py", "graphify_integrity.py", "graphify_inputs.py", "graphify_bindings.py"]) {
    fs.copyFileSync(new URL(`../${name}`, import.meta.url), path.join(control, "scripts", name));
  }
  const name = path.basename(root);
  const declaration = { version: "fixture", repositories: [name], workspace_root: path.dirname(root), workspace_directory: ".reports/graphify/workspace", project_graph_directory: "graphify-out", exclude_patterns: [], repository_excludes: {} };
  fs.writeFileSync(path.join(control, "configs/mcp/graphify.json"), JSON.stringify(declaration));
  const paths = repositoryPaths(name, control, declaration);
  fs.mkdirSync(path.dirname(paths.graph), { recursive: true });
  const graph = JSON.stringify({ nodes: [{ id: "fixture" }], links: [] });
  fs.writeFileSync(paths.graph, graph);
  const baseline = sourceSnapshot(root, { graphify_version: "fixture", excludes: [],
    adapter_sha256: crypto.createHash('sha256').update(fs.readFileSync(path.join(control, 'scripts/graphify_extract.py'))).digest('hex'),
    integrity_sha256: crypto.createHash('sha256').update(fs.readFileSync(path.join(control, 'scripts/graphify_integrity.py'))).digest('hex'), python_hash_seed: 0,
    inputs_sha256: crypto.createHash('sha256').update(fs.readFileSync(path.join(control, 'scripts/graphify_inputs.py'))).digest('hex'),
    bindings_sha256: crypto.createHash('sha256').update(fs.readFileSync(path.join(control, 'scripts/graphify_bindings.py'))).digest('hex'),
    document_recipe: 2,
    custom_executable: path.join(control, 'missing-extractor') });
  const entry = { name, status: "READY", ...receipt(baseline), graph_sha256: crypto.createHash("sha256").update(graph).digest("hex") };
  const registry = path.join(control, ".reports/graphify/workspace/registry.json");
  const writeReceipt = item => fs.writeFileSync(registry, JSON.stringify({ repositories: [item] }));
  let executable = path.join(control, "missing-extractor");
  const run = mode => spawnSync(process.execPath, [path.join(control, "scripts/graphify-workspace.mjs"), mode, name], {
    encoding: "utf8", windowsHide: true, env: { ...process.env, GRAPHIFY_EXECUTABLE: executable },
  });
  const check = () => run("--check");
  writeReceipt(entry);
  assert.equal(check().status, 0);
  const { evaluateEvidence } = await import(pathToFileURL(path.join(control, "scripts/lib/qa-task-evidence.mjs")));
  const evidence = {
    context_gate_v1: { target_repository: root, target_sha: baseline.head, indexed_sha: baseline.head,
      channel: "graphify", freshness_evidence: "fixture", tool_receipts: [{ tool: "query_graph", project_path: paths.projectPath, receipt_ref: "fixture-query" }] },
    deployment: { component: "dashboard", mode: "stage-auto-deploy", source_sha: baseline.head, deployed_sha: baseline.head },
  };
  const priorExecutable = process.env.GRAPHIFY_EXECUTABLE;
  process.env.GRAPHIFY_EXECUTABLE = executable;
  try {
    assert.deepEqual(evaluateEvidence(evidence), [], "launcher принимает свежий граф, привязанный к source");
    evidence.context_gate_v1.tool_receipts[0].project_path = control;
    assert.ok(evaluateEvidence(evidence).some(reason => reason.includes("Graphify")), "чужой граф отклоняется");
    evidence.context_gate_v1.tool_receipts[0].project_path = paths.projectPath;
    fs.writeFileSync(path.join(root, "source.js"), "export const value = 2;\n");
    assert.ok(evaluateEvidence(evidence).some(reason => reason.includes("Graphify")), "изменение source делает граф stale");
    fs.writeFileSync(path.join(root, "source.js"), "export const value = 1;\n");
  } finally {
    if (priorExecutable === undefined) delete process.env.GRAPHIFY_EXECUTABLE;
    else process.env.GRAPHIFY_EXECUTABLE = priorExecutable;
  }
  // Исправный граф не требует установленного extractor и не меняет receipt.
  const freshReceipt = fs.readFileSync(registry, "utf8");
  assert.equal(run("--ensure").status, 0);
  assert.equal(fs.readFileSync(registry, "utf8"), freshReceipt);
  fs.writeFileSync(path.join(root, "source.js"), "export const value = 2;\n");
  const drift = check();
  assert.equal(drift.status, 1);
  assert.match(drift.stderr, /Содержимое/);
  const legacy = { ...entry };
  delete legacy.source_fingerprint;
  writeReceipt(legacy);
  const missing = check();
  assert.equal(missing.status, 1);
  assert.match(missing.stderr, /однократный/);
  writeReceipt(entry);
  const beforeLock = fs.readFileSync(registry, "utf8");
  const release = acquireFileLock(path.join(paths.projectPath, ".refresh.lock"));
  try {
    const blocked = run("--refresh");
    assert.equal(blocked.status, 1);
    assert.match(blocked.stderr, /GRAPHIFY LOCKED/);
    assert.equal(fs.readFileSync(registry, "utf8"), beforeLock);
  } finally { release(); }
  const failed = run("--ensure");
  assert.equal(failed.status, 1);
  assert.match(failed.stderr, /FALLBACK_REQUIRED/);
  assert.match(failed.stderr, /refresh-failed/);
  assert.equal((failed.stdout.match(/индексация/g) ?? []).length, 1);
  assert.equal(fs.existsSync(path.join(paths.projectPath, ".refresh.lock")), false);
  assert.equal(fs.existsSync(`${registry}.lock`), false);
  assert.equal(JSON.parse(fs.readFileSync(registry, "utf8")).repositories[0].status, "BLOCKED");
  // Инкрементальный extractor сохраняет результат неизменного файла в своём --out.
  // Смена версии обязана дать новый результат, а не перепубликовать старый кэш.
  executable = path.join(control, "extractor.cjs");
  fs.writeFileSync(executable, `#!${process.execPath}
const fs = require('node:fs');
const path = require('node:path');
const out = process.argv[process.argv.indexOf('--out') + 1];
const target = path.join(out, 'graphify-out', 'graph.json');
fs.mkdirSync(path.dirname(target), {recursive: true});
if (!fs.existsSync(target)) fs.writeFileSync(target, JSON.stringify({nodes: [{id: require(${JSON.stringify(path.join(control, "configs/mcp/graphify.json"))}).version}], links: []}));
`);
  fs.chmodSync(executable, 0o755);
  assert.equal(run("--ensure").status, 0);
  assert.equal(JSON.parse(fs.readFileSync(paths.graph)).nodes[0].id, "fixture");
  declaration.version = "fixture-next";
  fs.writeFileSync(path.join(control, "configs/mcp/graphify.json"), JSON.stringify(declaration));
  assert.equal(run("--ensure").status, 0);
  assert.equal(JSON.parse(fs.readFileSync(paths.graph)).nodes[0].id, "fixture-next");
});

test("--ensure без выбранного репозитория не запускает массовое обновление", () => {
  const result = spawnSync(process.execPath, [fileURLToPath(new URL("../graphify-workspace.mjs", import.meta.url)), "--ensure"], { encoding: "utf8" });
  assert.equal(result.status, 1);
  assert.match(result.stderr, /требует один репозиторий/);
  assert.equal(result.stdout, "");
});

test("графы соседних checkout размещаются только в control-plane, обход allowlist запрещён", () => {
  const root = path.resolve("workspace/control-plane");
  const config = { repositories: ["product"], workspace_root: "..", workspace_directory: ".reports/graphify/workspace", project_graph_directory: "graphify-out" };
  const result = repositoryPaths("product", root, config);
  assert.equal(result.source, path.resolve(root, "../product"));
  assert.ok(result.graph.startsWith(path.join(root, ".reports")));
  assert.ok(!result.graph.startsWith(result.source + path.sep));
  assert.equal(result.graph, path.join(result.projectPath, "graphify-out", "graph.json"));
  assert.throws(() => repositoryPaths("../product", root, config), /workspace/);
  assert.throws(() => repositoryPaths("other", root, config), /workspace/);
});

test("документный граф сохраняет строки, реальные локальные ссылки и не создаёт внешние цели", t => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "graphify-docs-"));
  t.after(() => fs.rmSync(root, { recursive: true, force: true }));
  fs.mkdirSync(path.join(root, "docs"));
  fs.writeFileSync(path.join(root, "README.md"), "# Главная\n[Кейс](docs/case.md#проверка)\n[Внешняя](https://example.test)\n[Нет](missing.md)\n");
  fs.writeFileSync(path.join(root, "docs/case.md"), "# Кейс\n## Проверка\nРезультат\n```text\n# Пример внутри блока\n```\n");
  const graph = documentGraph(root, ["README.md", "docs/case.md"]);
  assert.ok(graph.nodes.length > 5);
  const edges = graph.links.filter(edge => edge.relation === "links_to");
  assert.equal(edges.length, 1);
  assert.equal(edges[0].source_location, "L2");
  assert.equal(edges[0].target, "doc:docs/case.md#L2");
  assert.ok(graph.nodes.find(node => node.id === "doc:docs/case.md#L2").attributes.excerpt.includes("Результат"));
  assert.equal(new Set(graph.nodes.map(node => node.id)).size, graph.nodes.length);
  assert.deepEqual(documentGraph(root, ["README.md", "docs/case.md"]), graph);
  const full = '# Раздел\n' + 'Полный текст секции. '.repeat(200);
  fs.writeFileSync(path.join(root, 'README.md'), full + '\n[Код](code.ts#L4)\n');
  const linked = documentGraph(root, ['README.md'], [{id: 'code_fn', source_file: 'code.ts', source_location: 'L4', _callable: true}]);
  const chunks = linked.nodes.filter(node => node.attributes?.text);
  assert.equal(chunks.map(node => node.attributes.text).join(''), full + '\n[Код](code.ts#L4)\n');
  assert.ok(chunks.every(node => node.attributes.text.length <= 1200));
  assert.ok(linked.links.some(edge => edge.target === 'code_fn' && edge.relation === 'links_to'));
});

test("linked worktree без symlink получает общий registry и отдельный source-bound граф", async t => {
  const { root, git } = sourceFixture(t, "slider-web-control-plane");
  const parent = fs.mkdtempSync(path.join(os.tmpdir(), "graphify-linked-"));
  t.after(() => fs.rmSync(parent, { recursive: true, force: true }));
  const linked = path.join(parent, "произвольное имя");
  git(["worktree", "add", "--detach", linked, "HEAD"]);
  execFileSync("git", ["-C", linked, "-c", "user.name=QA", "-c", "user.email=qa@example.test", "commit", "--allow-empty", "-qm", "другой SHA"], { windowsHide: true });
  const canonicalSnapshot = sourceSnapshot(root);
  const linkedSnapshot = sourceSnapshot(linked);
  assert.throws(() => assertSourceSnapshot({ source_sha: canonicalSnapshot.head, source_fingerprint: canonicalSnapshot.fingerprint }, linkedSnapshot), /SHA/);
  const name = path.basename(root);
  const declaration = { repositories: [name, "product"], workspace_root: "..", workspace_directory: ".reports/graphify/workspace", project_graph_directory: "graphify-out" };
  const canonical = repositoryPaths(name, root, declaration);
  const isolated = repositoryPaths(name, linked, declaration);
  assert.equal(isolated.source, fs.realpathSync.native(linked));
  assert.notEqual(isolated.projectPath, canonical.projectPath);
  assert.ok(isolated.projectPath.startsWith(canonical.projectPath + path.sep));
  assert.equal(graphifyRoots(linked, declaration).indexRoot, graphifyRoots(root, declaration).indexRoot);
  assert.equal(repositoryPaths("product", linked, declaration).source, path.resolve(fs.realpathSync.native(root), "../product"));
  const absolute = { ...declaration, workspace_directory: path.join(parent, "central"), workspace_root: parent };
  assert.equal(graphifyRoots(linked, absolute).indexRoot, absolute.workspace_directory);
  assert.equal(repositoryPaths("product", linked, absolute).source, path.join(parent, "product"));
  // Проверяем публичный launcher на реальном worktree с его штатным именем репозитория.
  const executable = path.join(linked, ".venv", process.platform === "win32" ? "Scripts/python.exe" : "bin/python");
  fs.mkdirSync(path.dirname(executable), { recursive: true });
  fs.writeFileSync(executable, "fixture");
  assert.equal(launchPlan({ root: linked, env: {} }).graph, isolated.graph);
  const registry = path.join(graphifyRoots(linked, declaration).indexRoot, "registry.json");
  const moduleUrl = new URL("../graphify-workspace.mjs", import.meta.url).href;
  await Promise.all([[canonical, canonicalSnapshot], [isolated, linkedSnapshot]].map(([paths, snapshot]) => new Promise((resolve, reject) => {
    const entry = { name, source_root: paths.source, project_path: paths.projectPath, source_sha: snapshot.head, status: "READY" };
    const child = spawn(process.execPath, ["--input-type=module", "-e", `import { updateRegistryEntry } from ${JSON.stringify(moduleUrl)}; updateRegistryEntry(${JSON.stringify(registry)}, ${JSON.stringify(entry)});`], { stdio: "ignore", windowsHide: true });
    child.once("error", reject);
    child.once("exit", code => code === 0 ? resolve() : reject(new Error(`registry writer: ${code}`)));
  })));
  updateRegistryEntry(registry, { name, source_root: isolated.source, project_path: isolated.projectPath, status: "BLOCKED", reason: "fixture" });
  const entries = JSON.parse(fs.readFileSync(registry)).repositories;
  assert.equal(entries.length, 2);
  assert.equal(entries.find(item => item.project_path === canonical.projectPath).status, "READY");
  assert.equal(entries.find(item => item.project_path === isolated.projectPath).source_sha, linkedSnapshot.head);
  assert.equal(entries.find(item => item.project_path === canonical.projectPath).source_sha, canonicalSnapshot.head);
  assert.equal(entries.find(item => item.project_path === isolated.projectPath).status, "BLOCKED");
});

test("CLI-guard узнаёт тот же файл при junction и другом регистре буквы диска", t => {
  const self = fileURLToPath(import.meta.url);
  const selfUrl = import.meta.url;
  assert.equal(isDirectInvocation(self, selfUrl), true, "прямой запуск — CLI-ветка");

  const other = path.join(os.tmpdir(), `graphify-other-${process.pid}.mjs`);
  fs.writeFileSync(other, "// другой файл\n");
  t.after(() => fs.rmSync(other, { force: true }));
  assert.equal(isDirectInvocation(other, selfUrl), false, "чужой файл — не CLI-ветка");

  if (process.platform !== "win32") return;
  const lower = self.replace(/^([A-Z]):/, (match, drive) => `${drive.toLowerCase()}:`);
  assert.equal(isDirectInvocation(lower, selfUrl), true, "другой регистр буквы диска — CLI-ветка");
});
