#!/usr/bin/env node
import fs from "node:fs";
import path from "node:path";
import { execFileSync } from "node:child_process";

const ROOT = path.resolve(import.meta.dirname, "..");
const binaryExtensions = new Set([
  ".gif", ".ico", ".jpeg", ".jpg", ".pdf", ".png", ".pptx", ".webp", ".xlsx", ".zip",
]);
const tracked = execFileSync("git", ["ls-files", "-z"], {
  cwd: ROOT,
  encoding: "utf8",
}).split("\0").filter(Boolean);

let changed = 0;
for (const relative of tracked) {
  if (binaryExtensions.has(path.extname(relative).toLowerCase())) continue;
  const target = path.join(ROOT, relative);
  const before = fs.readFileSync(target);
  if (before.includes(0)) continue;
  const normalized = Buffer.from(before.toString("utf8").replace(/\r\n?/g, "\n"), "utf8");
  if (!before.equals(normalized)) {
    fs.writeFileSync(target, normalized);
    changed += 1;
  }
}

console.log(`LINE ENDINGS NORMALIZED: changed=${changed}, tracked=${tracked.length}`);
