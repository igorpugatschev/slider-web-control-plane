#!/usr/bin/env node
// Наблюдение за историей control-plane: снимок метрик и дельта с прошлого запуска.
// Запуск: node scripts/git-observe.mjs [--save]
// Снимки: .reports/observation/snapshots/ (ignored), описание — docs/slider-ai/git-observation.md
import { execFileSync } from "node:child_process";
import { readFileSync, writeFileSync, mkdirSync, existsSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const SNAP_DIR = join(ROOT, ".reports", "observation", "snapshots");
const LATEST = join(SNAP_DIR, "latest.json");
const WINDOW = "--since=90.days.ago";
const GENERATED = ["docs/codemap/", "docs/agent-flow-codemap/"];
const isGenerated = (p) => GENERATED.some((g) => p.startsWith(g));

function git(args) {
  return execFileSync("git", args, { cwd: ROOT, encoding: "utf8", maxBuffer: 64 * 1024 * 1024 });
}
function parseLog(range) {
  const raw = git(["log", ...range, "--date=short", "--pretty=format:@@@%H|%an|%ad|%s", "--numstat"]);
  const commits = [];
  let cur = null;
  for (const line of raw.split("\n")) {
    if (line.startsWith("@@@")) {
      const [h, an, ad, s] = line.slice(3).split("|");
      cur = { h, an, ad, s, files: [], ins: 0, del: 0, genIns: 0, genDel: 0 };
      commits.push(cur);
    } else if (line.trim() && cur) {
      const [a, d, p] = line.split("\t");
      if (!p) continue;
      const ia = Number(a) || 0;
      const dd = Number(d) || 0;
      cur.files.push(p);
      if (isGenerated(p)) { cur.genIns += ia; cur.genDel += dd; }
      else { cur.ins += ia; cur.del += dd; }
    }
  }
  return commits;
}
function median(xs) {
  if (!xs.length) return 0;
  const s = [...xs].sort((a, b) => a - b);
  return s[Math.floor(s.length / 2)];
}
function summarize(commits) {
  const touch = new Map();
  const cat = {};
  const authors = {};
  let ins = 0, del = 0, genIns = 0, genDel = 0, genOnly = 0;
  for (const c of commits) {
    ins += c.ins; del += c.del; genIns += c.genIns; genDel += c.genDel;
    if (c.files.length && c.files.every(isGenerated)) genOnly++;
    const m = c.s.match(/^([a-zA-Zа-яА-Я_-]+):/);
    const k = m ? m[1].toLowerCase() : "other";
    cat[k] = (cat[k] || 0) + 1;
    authors[c.an] = (authors[c.an] || 0) + 1;
    for (const p of new Set(c.files)) if (!isGenerated(p)) touch.set(p, (touch.get(p) || 0) + 1);
  }
  const sizes = commits.map((c) => c.ins + c.del);
  const total = genIns + genDel + ins + del;
  return {
    commits: commits.length,
    lines: { content: { ins, del }, generated: { ins: genIns, del: genDel }, generatedShare: total ? Number(((genIns + genDel) / total).toFixed(3)) : 0 },
    generatedOnlyCommits: genOnly,
    medianCommitLines: median(sizes),
    categories: cat,
    authors,
    topFiles: Object.fromEntries([...touch.entries()].sort((a, b) => b[1] - a[1]).slice(0, 10)),
  };
}

const head = git(["rev-parse", "HEAD"]).trim();
const date = git(["log", "-1", "--date=short", "--pretty=%ad"]).trim();
const prev = existsSync(LATEST) ? JSON.parse(readFileSync(LATEST, "utf8")) : null;

let delta;
try {
  delta = { base: prev ? prev.head : "90d", ...summarize(parseLog(prev ? [`${prev.head}..HEAD`] : [WINDOW])) };
} catch {
  delta = { base: "unresolved", note: "прошлый head недоступен, дельта не посчитана" };
}

const current = {
  head,
  date,
  agentsLines: Number(git(["show", "HEAD:AGENTS.md"]).split("\n").length - 1),
  projectStatusLines: Number(git(["show", "HEAD:PROJECT_STATUS.md"]).split("\n").length - 1),
  ninetyDays: summarize(parseLog([WINDOW])),
  delta,
};

mkdirSync(SNAP_DIR, { recursive: true });
if (process.argv.includes("--save")) {
  writeFileSync(join(SNAP_DIR, `${date}-${head.slice(0, 7)}.json`), JSON.stringify(current, null, 2) + "\n");
  writeFileSync(LATEST, JSON.stringify(current, null, 2) + "\n");
}

const d = current.delta;
const top = Object.entries(d.topFiles || {}).slice(0, 6).map(([p, n]) => `${p} (${n})`).join(", ");
console.log(`SNAPSHOT ${date} ${head.slice(0, 7)}`);
console.log(`AGENTS.md ${current.agentsLines} строк, PROJECT_STATUS.md ${current.projectStatusLines} строк`);
console.log(`DELTA с ${d.base === "90d" ? "окна 90 дней" : d.base.slice(0, 7)}: ${d.commits} коммитов`);
if (d.commits) {
  console.log(`  строк: содержательных +${d.lines.content.ins}/-${d.lines.content.del}, сгенерированных ${Math.round(d.lines.generatedShare * 100)}%`);
  console.log(`  только генерация: ${d.generatedOnlyCommits}, медиана коммита ${d.medianCommitLines} строк`);
  console.log(`  топ файлов: ${top || "—"}`);
  const cats = Object.entries(d.categories).sort((a, b) => b[1] - a[1]).slice(0, 5).map(([k, v]) => `${k}=${v}`).join(" ");
  console.log(`  категории: ${cats}`);
}
console.log(process.argv.includes("--save") ? `baseline сохранён: ${SNAP_DIR}` : "режим без сохранения (--save)");
