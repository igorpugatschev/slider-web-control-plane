#!/usr/bin/env node
import fs from "node:fs";
import path from "node:path";
import { execFileSync } from "node:child_process";
import { fileURLToPath } from "node:url";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const FORBIDDEN_BASENAMES = new Set([".secret", ".env", ".env.local", "auth.json"]);
const FORBIDDEN_SUFFIXES = [".pem", ".key"];
const CREDENTIAL_URL = /:\/\/[^\s/@:]+:[^\s/@]+@/;
const SECRET_ASSIGNMENT = /(?:api[_-]?key|access[_-]?token|client[_-]?secret|password)\s*[:=]\s*["']?(?!<|\$\{|example|dummy|test|fake|process\.|secret\[)[A-Za-z0-9_+\/.=-]{12,}/i;

const git = (args) => execFileSync("git", args, { cwd: ROOT, encoding: "utf8" });

export function isForbiddenSecretPath(file) {
  const base = path.posix.basename(file.toLowerCase());
  return FORBIDDEN_BASENAMES.has(base)
    || FORBIDDEN_SUFFIXES.some((suffix) => base.endsWith(suffix));
}

export function suspiciousAddedLines(diff) {
  const findings = [];
  let file = "unknown";
  let targetLine = 0;
  for (const line of diff.split(/\r?\n/)) {
    if (line.startsWith("+++ b/")) { file = line.slice(6); continue; }
    const hunk = line.match(/^@@ -\d+(?:,\d+)? \+(\d+)/);
    if (hunk) { targetLine = Number(hunk[1]); continue; }
    if (line.startsWith("+") && !line.startsWith("+++")) {
      if (CREDENTIAL_URL.test(line) || SECRET_ASSIGNMENT.test(line)) findings.push(`подозрительная строка ${file}:${targetLine}`);
      targetLine += 1;
    } else if (!line.startsWith("-")) targetLine += 1;
  }
  return findings;
}

export function checkSecrets() {
  const errors = [];
  const tracked = git(["ls-files"]).trim().split("\n").filter(Boolean);
  const staged = git(["diff", "--cached", "--name-only", "--diff-filter=ACMR"]).trim().split("\n").filter(Boolean);
  for (const file of tracked.filter(isForbiddenSecretPath)) errors.push(`tracked secret path: ${file}`);
  for (const file of staged.filter(isForbiddenSecretPath)) errors.push(`staged secret path: ${file}`);
  errors.push(...suspiciousAddedLines(git(["diff", "--cached", "--unified=0", "--no-color"])).map((message) => `staged content: ${message}`));

  const localSecret = path.join(ROOT, ".secret");
  if (fs.existsSync(localSecret)) {
    try { git(["check-ignore", "-q", ".secret"]); } catch { errors.push(".secret не игнорируется Git"); }
    const mode = fs.statSync(localSecret).mode & 0o777;
    if (mode !== 0o600) errors.push(`.secret имеет права ${mode.toString(8)}, требуется 600`);
  }
  return errors;
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  const errors = checkSecrets();
  if (errors.length) {
    console.error(`CONTROL-PLANE SECRETS BLOCKED:\n- ${errors.join("\n- ")}`);
    process.exit(1);
  }
  console.log("CONTROL-PLANE SECRETS: PASS");
}
