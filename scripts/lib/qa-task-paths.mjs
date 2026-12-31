// Сравнение путей в гейтах QA-контура.
// git на Windows печатает `C:/Users/...`, realpath/canonical — `C:\Users\...`,
// поэтому побайтовое сравнение ложно блокирует корректный task-worktree.
import { existsSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { spawnSync } from "node:child_process";

// POSIX-раскладка venv (macOS/Linux) и Windows-раскладка (Scripts/python.exe).
export const VENV_PYTHON_CANDIDATES = [".venv/bin/python", ".venv/Scripts/python.exe"];

export function normalizePath(value) {
  const normalized = resolve(value).replace(/\\/g, "/");
  // ФС Windows регистронезависима: разный регистр не должен менять вердикт.
  return process.platform === "win32" ? normalized.toLowerCase() : normalized;
}

export function samePath(left, right) {
  return normalizePath(left) === normalizePath(right);
}

export function resolveVenvPython(worktree) {
  for (const relative of VENV_PYTHON_CANDIDATES) {
    const candidate = join(worktree, relative);
    if (existsSync(candidate)) return { path: candidate, relative };
  }
  return null;
}

// Основной checkout клона: из linked worktree git-common-dir указывает на
// основной .git, поэтому общие каталоги (локи, sibling-репозитории)
// разрешаются туда из любого worktree. Вне git-репозитория — fallback на корень.
export function controlMainRoot(controlRoot) {
  const result = spawnSync("git", ["-C", controlRoot, "rev-parse", "--path-format=absolute", "--git-common-dir"], { encoding: "utf8" });
  const commonDir = result.status === 0 ? result.stdout.trim() : "";
  return commonDir ? dirname(commonDir) : controlRoot;
}
