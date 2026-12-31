// Контракт сравнения путей и поиска venv-интерпретатора в QA-гейтах:
// Windows git печатает `C:/...`, realpath возвращает `C:\...` — гейт не должен
// блокировать корректный task-worktree и должен находить оба layouts venv.
// Запуск: node scripts/tests/test-qa-task-paths.mjs
import assert from "node:assert/strict";
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import test from "node:test";
import { normalizePath, resolveVenvPython, samePath } from "../lib/qa-task-paths.mjs";

const win32 = process.platform === "win32";

test("сравнение путей не зависит от разделителей и регистра на Windows", () => {
  const withBackslashes = win32 ? "C:\\Users\\qa\\worktrees\\slider-autotests-1" : "/tmp/qa/worktrees/slider-autotests-1";
  const withSlashes = withBackslashes.replace(/\\/g, "/");
  assert.equal(samePath(withBackslashes, withSlashes), true);
  assert.equal(normalizePath(withBackslashes).includes("\\"), false);
  if (win32) {
    assert.equal(samePath("C:\\Users\\QA\\Worktrees\\Slider-Autotests-1", withSlashes), true);
  }
});

test("разные пути не считаются одним worktree", () => {
  const root = win32 ? "C:\\Users\\qa\\worktrees" : "/tmp/qa/worktrees";
  assert.equal(samePath(join(root, "slider-autotests-1"), join(root, "slider-autotests-11")), false);
  assert.equal(samePath(join(root, "slider-autotests-1"), join(root, "slider-autotests-1", "..", "slider-autotests-2")), false);
});

test("находит POSIX- и Windows-раскладку venv", (t) => {
  const root = mkdtempSync(join(tmpdir(), "qa-venv-"));
  t.after(() => rmSync(root, { recursive: true, force: true }));

  assert.equal(resolveVenvPython(root), null, "пустой worktree без venv не даёт интерпретатор");

  mkdirSync(join(root, ".venv/Scripts"), { recursive: true });
  writeFileSync(join(root, ".venv/Scripts/python.exe"), "");
  const windowsLayout = resolveVenvPython(root);
  assert.equal(windowsLayout.relative, ".venv/Scripts/python.exe");

  mkdirSync(join(root, ".venv/bin"), { recursive: true });
  writeFileSync(join(root, ".venv/bin/python"), "");
  const posixLayout = resolveVenvPython(root);
  assert.equal(posixLayout.relative, ".venv/bin/python", "POSIX-layout имеет приоритет");
  assert.equal(posixLayout.path, join(root, ".venv/bin/python"));
});

console.log("QA TASK PATH CONTRACT: PASS");
