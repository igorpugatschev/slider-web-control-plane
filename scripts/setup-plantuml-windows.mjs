#!/usr/bin/env node
// Закреплённый переносимый PlantUML: без изменения PATH и системной Java.
import { existsSync, mkdirSync, readFileSync, writeFileSync, readdirSync } from 'node:fs';
import { createHash } from 'node:crypto';
import { spawnSync } from 'node:child_process';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const root = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const runtime = join(root, '.reports/tooling/plantuml');
const packages = [
  {name: 'jre.zip', url: 'https://github.com/adoptium/temurin21-binaries/releases/download/jdk-21.0.12.1%2B1/OpenJDK21U-jre_x64_windows_hotspot_21.0.12.1_1.zip',
    sha256: 'd35f31e712f0fcf6ac5a093edc90204fbff22f720ba3950bd09d331d5e621636'},
  {name: 'plantuml.jar', url: 'https://github.com/plantuml/plantuml/releases/download/v1.2026.9/plantuml.jar',
    sha256: 'aa4a1d06f8911c4b842beff4828dd955be431692b631a312d04c0e9fab9581de'},
];
function checked(command, args) {
  const result = spawnSync(command, args, {encoding: 'utf8'});
  if (result.error || result.status !== 0) throw new Error(result.error?.message || result.stderr || result.stdout);
  return `${result.stdout || ''}${result.stderr || ''}`.trim();
}
if (process.platform !== 'win32' || process.arch !== 'x64') throw new Error('Поддерживается только Windows x64');
const apply = process.argv.includes('--apply');
if (apply) mkdirSync(runtime, {recursive: true});
for (const pkg of packages) {
  const target = join(runtime, pkg.name);
  if (!existsSync(target)) {
    if (!apply) { console.log(`MISSING: ${pkg.name}; установка: node scripts/setup-plantuml-windows.mjs --apply`); continue; }
    const response = await fetch(pkg.url);
    if (!response.ok) throw new Error(`Загрузка ${pkg.name}: HTTP ${response.status}`);
    const data = Buffer.from(await response.arrayBuffer());
    if (createHash('sha256').update(data).digest('hex') !== pkg.sha256) throw new Error(`SHA256 MISMATCH: ${pkg.name}`);
    writeFileSync(target, data);
  }
  if (createHash('sha256').update(readFileSync(target)).digest('hex') !== pkg.sha256) throw new Error(`SHA256 MISMATCH: ${pkg.name}`);
}
if (!existsSync(runtime)) process.exit(1);
let javaDir = readdirSync(runtime).find(name => name.startsWith('jdk-'));
if (!javaDir && apply) {
  const quote = text => `'${text.replaceAll("'", "''")}'`;
  checked('powershell.exe', ['-NoProfile', '-NonInteractive', '-Command',
    `Expand-Archive -LiteralPath ${quote(join(runtime, 'jre.zip'))} -DestinationPath ${quote(runtime)}`]);
  javaDir = readdirSync(runtime).find(name => name.startsWith('jdk-'));
}
if (!javaDir) throw new Error('JRE отсутствует; запустите --apply');
const java = join(runtime, javaDir, 'bin/java.exe');
console.log(checked(java, ['-jar', join(runtime, 'plantuml.jar'), '-version']));
console.log(`PLANTUML_JAVA=${java}`);
console.log(`PLANTUML_JAR=${join(runtime, 'plantuml.jar')}`);
