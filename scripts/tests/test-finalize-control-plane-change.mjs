import assert from "node:assert/strict";
import test from "node:test";

import {
  parseArgs,
  validateStagedState,
  generateAll,
} from "../finalize-control-plane-change.mjs";

test("изменение launch guide попадает в docgraph за одну финализацию", () => {
  let guideRevision = 0;
  let graphRevision = -1;
  let mapRevision = -1;
  generateAll((_command, [script]) => {
    if (script.endsWith("generate-qa-launch-guide.mjs")) guideRevision += 1;
    if (script.endsWith("generate-agent-docgraph.mjs")) graphRevision = guideRevision;
    if (script.endsWith("update-codexcli-codemap.mjs")) mapRevision = graphRevision;
  });
  assert.equal(guideRevision, 1);
  assert.equal(graphRevision, guideRevision, "docgraph потерял новую версию Markdown guide");
  assert.equal(mapRevision, graphRevision, "основная карта должна включать завершённый docgraph");
});

const mapPaths = [
  "docs/codemap/codemap.html",
  "docs/codemap/codemap.json",
  "docs/codemap/codemap.lock",
];

test("CLI различает write, check и staged gate", () => {
  assert.deepEqual(parseArgs([]), { check: false, fast: false, staged: false });
  assert.deepEqual(parseArgs(["--check", "--fast", "--staged"]), {
    check: true,
    fast: true,
    staged: true,
  });
  assert.throws(() => parseArgs(["--staged"]), /только вместе/);
  assert.throws(() => parseArgs(["--unknown"]), /неизвестные аргументы/);
});

test("staged gate требует полный комплект основной codemap", () => {
  assert.throws(
    () => validateStagedState({ stagedPaths: ["AGENTS.md"], unstagedPaths: [] }),
    /полный комплект основной codemap/,
  );
  assert.doesNotThrow(() => validateStagedState({
    stagedPaths: ["AGENTS.md", ...mapPaths],
    unstagedPaths: [],
  }));
});

test("staged gate запрещает незастейдженные authored-файлы", () => {
  assert.throws(
    () => validateStagedState({
      stagedPaths: ["AGENTS.md", ...mapPaths],
      unstagedPaths: ["scripts/check-agent-layer.sh"],
    }),
    /незастейдженные tracked-изменения/,
  );
});

test("staged gate подсказывает про несовместимость с pathspec-коммитом", () => {
  assert.throws(
    () => validateStagedState({
      stagedPaths: ["AGENTS.md", ...mapPaths],
      unstagedPaths: ["scripts/check-agent-layer.sh"],
    }),
    /[Pp]athspec-коммит[\s\S]*deliver-control-plane-change/,
  );
});

test("generated drift проверяется генераторами и не дублируется staged gate", () => {
  assert.doesNotThrow(() => validateStagedState({
    stagedPaths: ["docs/codemap/codemap.json"],
    unstagedPaths: ["docs/codemap/codemap.html"],
  }));
});

test("staged gate принимает новый authored-файл после его добавления в index", () => {
  assert.doesNotThrow(() => validateStagedState({
    stagedPaths: ["scripts/new-tool.mjs", ...mapPaths],
    unstagedPaths: [],
  }));
});
