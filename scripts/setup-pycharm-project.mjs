#!/usr/bin/env node
// Подготовка JetBrains IDE (PyCharm) к работе с control-plane репозиторием.
//
// Воспроизводимо создаёт локальное состояние IDE, которое иначе настраивается
// только руками в GUI и не переносится на другой ПК:
//
//   .idea/misc.xml            — project SDK (интерпретатор <repo>/.venv);
//   .idea/<repo>.iml          — exclude-папки тяжёлых каталогов (.reports,
//                               .venv, node_modules runtime-инструментов);
//   .idea/runConfigurations/  — запуски гейтов репозитория (check-agent-layer,
//                               codemap, finalize, pytest, graphify);
//   options/jdk.table.xml     — регистрация virtualenv-SDK в IDE;
//   plugins/<...>             — установка совместимой версии плагина OpenCode;
//   disabled_plugins.txt      — снятие запрета с этого плагина.
//
// Всё .idea-состояние и конфиг IDE лежат вне git (.gitignore), поэтому скрипт
// является единственным способом повторить настройку на другой машине.
//
// Запуск:
//   node scripts/setup-pycharm-project.mjs                 # план (dry-run)
//   node scripts/setup-pycharm-project.mjs --apply         # применить
//   node scripts/setup-pycharm-project.mjs --check         # проверить состояние
//   node scripts/setup-pycharm-project.mjs --project <dir> # другой репозиторий
//   node scripts/setup-pycharm-project.mjs --ide-home <dir># путь к IDE
//   node scripts/setup-pycharm-project.mjs --no-plugins    # без плагинов
//   node scripts/setup-pycharm-project.mjs --plugin 35185  # другой плагин
//
// Перед --apply IDE должна быть закрыта: PyCharm перезаписывает jdk.table.xml
// и workspace.xml при выходе и затрёт изменения.

import crypto from "node:crypto";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { execFileSync } from "node:child_process";

// Excludes повторяют реальные тяжёлые каталоги обоих control-plane репозиториев;
// отсутствующие в проекте пути просто пропускаются.
const PROJECT_EXCLUDES = [
  ".venv",
  ".reports",
  ".playwright-mcp",
  ".worktrees",
  ".pytest_cache",
  ".local-knowledge",
  ".opencode/node_modules",
  "qa-agent-methodology/node_modules",
  "tools/e2e-runtime/node_modules",
  "tools/playwright-mcp-runtime/node_modules",
];

// Run-конфигурации гейтов; создаётся только то, что реально есть в проекте.
const RUN_CONFIGS = [
  { file: "check_agent_layer", name: "check-agent-layer", script: "./scripts/check-agent-layer.sh", path: "scripts/check-agent-layer.sh", options: "" },
  { file: "check_agent_layer_cross_repo", name: "check-agent-layer (cross-repo)", script: "./scripts/check-agent-layer.sh", path: "scripts/check-agent-layer.sh", options: "--cross-repo" },
  { file: "codemap_check", name: "codemap: check", script: "node scripts/check-codemap.js", path: "scripts/check-codemap.js", options: "" },
  { file: "finalize_control_plane_change", name: "finalize: control-plane change", script: "node scripts/finalize-control-plane-change.mjs", path: "scripts/finalize-control-plane-change.mjs", options: "" },
  { file: "graphify_ensure", name: "graphify: ensure graph", script: "node scripts/graphify-workspace.mjs", path: "scripts/graphify-workspace.mjs", options: "--ensure <project>" },
  { file: "pytest_scripts_tests", name: "pytest: scripts/tests", script: "./.venv/bin/python", path: ".venv/bin/python", options: "-m pytest scripts/tests/ -q" },
];

const RUN_CONFIG_REQUIRES = {
  check_agent_layer: "scripts/check-agent-layer.sh",
  check_agent_layer_cross_repo: "scripts/check-agent-layer.sh",
  codemap_check: "scripts/check-codemap.js",
  finalize_control_plane_change: "scripts/finalize-control-plane-change.mjs",
  graphify_ensure: "scripts/graphify-workspace.mjs",
  pytest_scripts_tests: "scripts/tests",
};

// OpenCode V2 UI: клиент v2-API, который видит локальный сервис opencode 2.x
// и его сессии. Популярный OpenCode UI (29744) работает с v1-API (/session,
// /global/health) и с opencode 2.x сессии не показывает.
const DEFAULT_PLUGINS = [{ id: 35185, name: "OpenCode V2 UI (unofficial)" }];

function parseArgs(argv) {
  const options = {
    apply: false,
    check: false,
    json: false,
    plugins: true,
    projects: [],
    ideHome: null,
    configDir: null,
    allowRunning: false,
    pluginIds: [],
  };
  for (let index = 0; index < argv.length; index += 1) {
    const arg = argv[index];
    if (arg === "--apply") options.apply = true;
    else if (arg === "--check") options.check = true;
    else if (arg === "--json") options.json = true;
    else if (arg === "--no-plugins") options.plugins = false;
    else if (arg === "--allow-running") options.allowRunning = true;
    else if (arg === "--help" || arg === "-h") options.help = true;
    else if (arg === "--project") options.projects.push(path.resolve(argv[(index += 1)]));
    else if (arg === "--ide-home") options.ideHome = path.resolve(argv[(index += 1)]);
    else if (arg === "--config-dir") options.configDir = path.resolve(argv[(index += 1)]);
    else if (arg === "--plugin") options.pluginIds.push(argv[(index += 1)]);
    else throw new Error(`Неизвестный аргумент: ${arg}`);
  }
  return options;
}

const HELP = `Настройка JetBrains IDE для control-plane проекта.

  --apply            записать изменения (по умолчанию только план)
  --check            проверить состояние и выйти с кодом 1 при drift
  --project <dir>    проект; можно повторять (по умолчанию текущий каталог)
  --ide-home <dir>   каталог IDE с product-info.json
  --config-dir <dir> каталог конфигурации IDE (по умолчанию определяется)
  --plugin <id>      id плагина JetBrains Marketplace; можно повторять
  --no-plugins       не устанавливать плагины
  --allow-running    не отказываться при запущенной IDE (опасно)
  --json             машинный отчёт
`;

function readProductInfo(ideHome) {
  const infoPath = path.join(ideHome, "Resources", "product-info.json");
  const fallback = path.join(ideHome, "product-info.json");
  const file = fs.existsSync(infoPath) ? infoPath : fallback;
  const info = JSON.parse(fs.readFileSync(file, "utf8"));
  return { ...info, home: ideHome };
}

function detectIde(options) {
  if (options.ideHome) return readProductInfo(options.ideHome);
  const candidates = [];
  if (process.platform === "darwin") {
    for (const app of ["PyCharm.app", "IntelliJ IDEA Ultimate.app", "IntelliJ IDEA.app"]) {
      candidates.push(path.join("/Applications", app, "Contents"));
      candidates.push(path.join(os.homedir(), "Applications", app, "Contents"));
    }
  } else if (process.platform === "win32") {
    const local = process.env.LOCALAPPDATA || "";
    for (const dir of ["Programs/PyCharm", "Programs/PyCharm Professional", "JetBrains/PyCharm"]) {
      candidates.push(path.join(local, dir));
    }
  } else {
    for (const dir of ["/opt/pycharm", "/opt/pycharm-professional", "/usr/share/pycharm"]) {
      candidates.push(dir);
    }
  }
  for (const candidate of candidates) {
    const marker = path.join(candidate, "Resources", "product-info.json");
    if (fs.existsSync(marker)) return readProductInfo(candidate);
    if (fs.existsSync(path.join(candidate, "product-info.json"))) return readProductInfo(candidate);
  }
  throw new Error("не найдена установка JetBrains IDE; укажите --ide-home");
}

function jetbrainsRoot() {
  if (process.platform === "darwin") {
    return path.join(os.homedir(), "Library", "Application Support", "JetBrains");
  }
  if (process.platform === "win32") {
    return path.join(process.env.APPDATA || path.join(os.homedir(), "AppData", "Roaming"), "JetBrains");
  }
  return path.join(process.env.XDG_CONFIG_HOME || path.join(os.homedir(), ".config"), "JetBrains");
}

function detectConfigDir(ide, options) {
  if (options.configDir) return options.configDir;
  const root = jetbrainsRoot();
  const direct = path.join(root, ide.dataDirectoryName);
  if (fs.existsSync(direct)) return direct;
  if (!fs.existsSync(root)) throw new Error(`нет каталога конфигурации ${root}; укажите --config-dir`);
  const prefix = ide.dataDirectoryName.replace(/\d.*$/, "");
  const matches = fs
    .readdirSync(root)
    .filter((entry) => entry.startsWith(prefix))
    .sort()
    .reverse();
  if (matches.length === 0) throw new Error(`нет каталога ${prefix}* в ${root}; укажите --config-dir`);
  return path.join(root, matches[0]);
}

function parsePyvenvConfig(project) {
  const cfgPath = path.join(project, ".venv", "pyvenv.cfg");
  if (!fs.existsSync(cfgPath)) return null;
  const config = {};
  for (const line of fs.readFileSync(cfgPath, "utf8").split(/\r?\n/)) {
    const match = /^([^=]+)=\s*(.*)$/.exec(line.trim());
    if (match) config[match[1].trim()] = match[2].trim();
  }
  return config;
}

function detectSdk(project) {
  const venv = path.join(project, ".venv");
  const python = process.platform === "win32"
    ? path.join(venv, "Scripts", "python.exe")
    : path.join(venv, "bin", "python");
  const config = parsePyvenvConfig(project);
  if (!config || !fs.existsSync(python)) return null;
  const version = (config.version || "").split(/\s+/)[0];
  const shortVersion = version.split(".").slice(0, 2).join(".");
  const home = config.home || "";
  if (!version || !home) return null;

  const base = process.platform === "win32" ? home : path.dirname(home);
  const roots =
    process.platform === "win32"
      ? [path.join(base, "Lib"), path.join(venv, "Lib", "site-packages")]
      : [
          path.join(base, "lib", `python${shortVersion}`),
          path.join(base, "lib", `python${shortVersion}`, "lib-dynload"),
          path.join(venv, "lib", `python${shortVersion}`, "site-packages"),
        ];

  return {
    name: `Python ${shortVersion} (${path.basename(project)})`,
    version: `Python ${version}`,
    homePath: python,
    roots: roots.filter((root) => fs.existsSync(root)),
    python,
  };
}

function xmlEscape(value) {
  return String(value)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function miscXml(sdk) {
  return `<?xml version="1.0" encoding="UTF-8"?>
<project version="4">
  <component name="ProjectRootManager" version="2" project-jdk-name="${xmlEscape(sdk.name)}" project-jdk-type="Python SDK" />
</project>
`;
}

// IDE дописывает в misc.xml свои компоненты (например, Black). Скрипт меняет только
// ProjectRootManager, остальное содержимое сохраняется.
function mergeMiscXml(existing, sdk) {
  const component = `  <component name="ProjectRootManager" version="2" project-jdk-name="${xmlEscape(sdk.name)}" project-jdk-type="Python SDK" />`;
  if (!existing) return miscXml(sdk);
  if (/<component name="ProjectRootManager"[^>]*\/>/.test(existing)) {
    return existing.replace(/[ \t]*<component name="ProjectRootManager"[^>]*\/>/, component);
  }
  if (existing.includes("</project>")) {
    return existing.replace("</project>", `${component}\n</project>`);
  }
  return miscXml(sdk);
}

function imlXml(project, excludes) {
  const excludeLines = excludes
    .map((entry) => `      <excludeFolder url="file://$MODULE_DIR$/${entry}" />`)
    .join("\n");
  const templates = path.join(project, "qa-agent-methodology", "templates");
  const templatesBlock = fs.existsSync(templates)
    ? `  <component name="TemplatesService">
    <option name="TEMPLATE_FOLDERS">
      <list>
        <option value="$MODULE_DIR$/qa-agent-methodology/templates" />
      </list>
    </option>
  </component>
`
    : "";
  return `<?xml version="1.0" encoding="UTF-8"?>
<module type="PYTHON_MODULE" version="4">
  <component name="NewModuleRootManager">
    <content url="file://$MODULE_DIR$">
${excludeLines}
    </content>
    <orderEntry type="inheritedJdk" />
    <orderEntry type="sourceFolder" forTests="false" />
  </component>
${templatesBlock}</module>
`;
}

function interpreterPath() {
  if (process.platform === "win32") return "cmd.exe";
  if (process.platform === "darwin") return "/bin/zsh";
  return "/bin/bash";
}

function runConfigXml(project, config) {
  const script = config.script.replace("<project>", path.basename(project));
  const scriptText = config.options ? `${script} ${config.options.replace("<project>", path.basename(project))}` : script;
  return `<component name="ProjectRunConfigurationManager">
  <configuration default="false" name="${xmlEscape(config.name)}" type="ShConfigurationType" factoryName="Shell Script">
    <option name="SCRIPT_TEXT" value="${xmlEscape(scriptText)}" />
    <option name="INDEPENDENT_SCRIPT_PATH" value="true" />
    <option name="SCRIPT_PATH" value="$PROJECT_DIR$/${xmlEscape(config.path)}" />
    <option name="SCRIPT_OPTIONS" value="${xmlEscape(config.options.replace("<project>", path.basename(project)))}" />
    <option name="INDEPENDENT_SCRIPT_WORKING_DIRECTORY" value="true" />
    <option name="SCRIPT_WORKING_DIRECTORY" value="$PROJECT_DIR$" />
    <option name="INTERPRET_PATH" value="${interpreterPath()}" />
    <envs />
    <method v="2" />
  </configuration>
</component>
`;
}

function sdkEntryXml(sdk, project) {
  const roots = sdk.roots
    .map((root) => `            <root url="file://${root.replace(/ /g, "%20")}" type="simple" />`)
    .concat('            <root url="file://$APPLICATION_HOME_DIR$/plugins/python-ce/helpers/typeshed/stdlib" type="simple" />')
    .join("\n");
  return `    <jdk version="2">
      <name value="${xmlEscape(sdk.name)}" />
      <type value="Python SDK" />
      <version value="${xmlEscape(sdk.version)}" />
      <homePath value="${xmlEscape(sdk.homePath)}" />
      <roots>
        <classPath>
          <root type="composite">
${roots}
          </root>
        </classPath>
        <sourcePath>
          <root type="composite" />
        </sourcePath>
      </roots>
      <additional ASSOCIATED_PROJECT_PATH="${xmlEscape(project)}" SDK_UUID="${randomUuid()}">
        <setting name="FLAVOR_ID" value="VirtualEnvSdkFlavor" />
      </additional>
    </jdk>
`;
}

function randomUuid() {
  const bytes = Array.from({ length: 16 }, () => Math.floor(Math.random() * 256));
  const hex = bytes.map((byte) => byte.toString(16).padStart(2, "0")).join("");
  return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-4${hex.slice(13, 16)}-a${hex.slice(17, 20)}-${hex.slice(20, 32)}`;
}

function readDotEnv(project) {
  const file = path.join(project, ".env");
  if (!fs.existsSync(file)) return {};
  const env = {};
  for (const line of fs.readFileSync(file, "utf8").split(/\r?\n/)) {
    const match = /^([A-Z0-9_]+)\s*=\s*(.*)$/.exec(line.trim());
    if (match) env[match[1]] = match[2].trim().replace(/^["']|["']$/g, "");
  }
  return env;
}

// Параметры подключений берутся из локального .env: DB_<ALIAS>_HOST/PORT/NAME/USER.
// Пароль не читается и не пишется — его вводит человек в IDE.
function detectDataSources(project) {
  const env = readDotEnv(project);
  const aliases = [
    ...new Set(
      Object.keys(env)
        .map((key) => /^DB_(.+)_HOST$/.exec(key))
        .filter(Boolean)
        .map((match) => match[1]),
    ),
  ].sort();
  const sources = [];
  for (const alias of aliases) {
    const host = env[`DB_${alias}_HOST`];
    const dbname = env[`DB_${alias}_NAME`];
    if (!host || !dbname) continue;
    sources.push({
      name: alias.toLowerCase(),
      host,
      port: env[`DB_${alias}_PORT`] || "5432",
      dbname,
      user: env[`DB_${alias}_USER`] || "",
    });
  }
  return sources;
}

function sourceUuid(source) {
  const hex = crypto
    .createHash("sha1")
    .update(`${source.name}:${source.host}:${source.port}/${source.dbname}`)
    .digest("hex");
  return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-4${hex.slice(13, 16)}-a${hex.slice(17, 20)}-${hex.slice(20, 32)}`;
}

function dataSourcesXml(sources) {
  const items = sources
    .map(
      (source) => `    <data-source source="LOCAL" name="${xmlEscape(source.name)}" uuid="${sourceUuid(source)}">
      <driver-ref>postgresql</driver-ref>
      <synchronize>true</synchronize>
      <jdbc-driver>org.postgresql.Driver</jdbc-driver>
      <jdbc-url>jdbc:postgresql://${xmlEscape(source.host)}:${xmlEscape(source.port)}/${xmlEscape(source.dbname)}</jdbc-url>
      <working-dir>$ProjectFileDir$</working-dir>
    </data-source>`,
    )
    .join("\n");
  return `<?xml version="1.0" encoding="UTF-8"?>
<project version="4">
  <component name="DataSourceManagerImpl" format="xml" multifile-model="true">
${items}
  </component>
</project>
`;
}

function dataSourcesLocalXml(sources, ide) {
  const items = sources
    .map(
      (source) => `    <data-source name="${xmlEscape(source.name)}" uuid="${sourceUuid(source)}">
      <secret-storage>master_key</secret-storage>${
        source.user ? `\n      <user-name>${xmlEscape(source.user)}</user-name>` : ""
      }
    </data-source>`,
    )
    .join("\n");
  return `<?xml version="1.0" encoding="UTF-8"?>
<project version="4">
  <component name="dataSourceStorageLocal" created-in="${ide.productCode}-${ide.buildNumber}">
${items}
  </component>
</project>
`;
  // IDE дописывает в этот файл database-info и schema-mapping после первого
  // подключения, поэтому проверяется инвариант, а не побайтовое совпадение.
}

function dataSourcesVerify(content, sources) {
  return sources.every(
    (source) =>
      content.includes(`<data-source name="${source.name}"`) &&
      (!source.user || content.includes(`<user-name>${source.user}</user-name>`)),
  );
}

function ideRunning(ide) {
  if (process.platform !== "darwin") return false;
  try {
    const out = execFileSync("pgrep", ["-f", `${ide.name}.app/Contents/MacOS/`], { encoding: "utf8" });
    return out.trim().length > 0;
  } catch {
    return false;
  }
}

function planProject(project, sdk, ide) {
  const files = [];
  if (sdk) {
    const miscFile = path.join(project, ".idea", "misc.xml");
    const miscExisting = fs.existsSync(miscFile) ? fs.readFileSync(miscFile, "utf8") : "";
    files.push({ file: miscFile, content: mergeMiscXml(miscExisting, sdk) });
    // Excludes перечисляются всегда, даже если каталог ещё не создан: вывод
    // детерминирован, а IDE не начнёт индексировать каталог, когда он появится.
    const excludes = PROJECT_EXCLUDES;
    files.push({
      file: path.join(project, ".idea", `${path.basename(project)}.iml`),
      content: imlXml(project, excludes),
    });
    for (const config of RUN_CONFIGS) {
      if (!fs.existsSync(path.join(project, RUN_CONFIG_REQUIRES[config.file]))) continue;
      files.push({
        file: path.join(project, ".idea", "runConfigurations", `${config.file}.xml`),
        content: runConfigXml(project, config),
      });
    }
    const sources = detectDataSources(project);
    if (sources.length) {
      files.push({ file: path.join(project, ".idea", "dataSources.xml"), content: dataSourcesXml(sources) });
      files.push({
        file: path.join(project, ".idea", "dataSources.local.xml"),
        content: dataSourcesLocalXml(sources, ide),
        verify: (content) => dataSourcesVerify(content, sources),
      });
    }
  }
  return files;
}

function sdkTablePath(configDir) {
  return path.join(configDir, "options", "jdk.table.xml");
}

function ensureSdk(configDir, sdk, project, apply) {
  const file = sdkTablePath(configDir);
  if (!fs.existsSync(file)) {
    return { action: "MISSING", detail: `${file} не создан: запустите IDE один раз с любым SDK` };
  }
  const content = fs.readFileSync(file, "utf8");
  if (content.includes(`<name value="${xmlEscape(sdk.name)}" />`)) {
    return { action: "OK", detail: `SDK «${sdk.name}» зарегистрирован` };
  }
  if (!apply) return { action: "PLAN", detail: `добавить SDK «${sdk.name}» в ${file}` };
  const backup = `${file}.bak-${timestamp()}`;
  fs.copyFileSync(file, backup);
  const closing = content.lastIndexOf("</component>");
  if (closing < 0) throw new Error(`не найден <component> в ${file}`);
  const updated = `${content.slice(0, closing)}${sdkEntryXml(sdk, project)}  ${content.slice(closing)}`;
  fs.writeFileSync(file, updated);
  return { action: "APPLY", detail: `SDK «${sdk.name}» добавлен (бэкап ${path.basename(backup)})` };
}

function timestamp() {
  const now = new Date();
  const pad = (value) => String(value).padStart(2, "0");
  return `${now.getFullYear()}${pad(now.getMonth() + 1)}${pad(now.getDate())}-${pad(now.getHours())}${pad(now.getMinutes())}${pad(now.getSeconds())}`;
}

async function latestPluginUpdate(ide, pluginId) {
  const url = `https://plugins.jetbrains.com/api/plugins/${pluginId}/updates?build=${ide.productCode}-${ide.buildNumber}`;
  const response = await fetch(url, { headers: { accept: "application/json" } });
  if (!response.ok) throw new Error(`marketplace ${pluginId}: HTTP ${response.status}`);
  const updates = await response.json();
  if (!Array.isArray(updates) || updates.length === 0) {
    throw new Error(`плагин ${pluginId} несовместим с ${ide.productCode}-${ide.buildNumber}`);
  }
  return updates[0];
}

async function ensurePlugin(ide, configDir, pluginId, apply) {
  const pluginDir = path.join(configDir, "plugins");
  const update = await latestPluginUpdate(ide, pluginId);
  // Каталог установки равен имени архива без версии: OpenCodeV2_UI-1.3.12.zip -> OpenCodeV2_UI.
  const zipName = path.basename(update.file, ".zip");
  const dirName = zipName.endsWith(`-${update.version}`)
    ? zipName.slice(0, -(update.version.length + 1))
    : zipName;
  const target = path.join(pluginDir, dirName);
  const jars = fs.existsSync(path.join(target, "lib"))
    ? fs.readdirSync(path.join(target, "lib")).filter((entry) => entry.endsWith(".jar"))
    : [];
  if (jars.some((entry) => entry.includes(update.version))) {
    return { action: "OK", detail: `плагин ${pluginId} ${update.version} установлен (${dirName})` };
  }
  if (!apply) return { action: "PLAN", detail: `установить плагин ${pluginId} ${update.version}` };
  const archiveUrl = `https://downloads.marketplace.jetbrains.com/files/${update.file}`;
  const response = await fetch(archiveUrl);
  if (!response.ok) throw new Error(`download ${pluginId}: HTTP ${response.status}`);
  const buffer = Buffer.from(await response.arrayBuffer());
  fs.mkdirSync(pluginDir, { recursive: true });
  const tempZip = path.join(os.tmpdir(), `jb-plugin-${pluginId}-${timestamp()}.zip`);
  fs.writeFileSync(tempZip, buffer);
  try {
    execFileSync("unzip", ["-q", "-o", tempZip, "-d", pluginDir]);
  } catch {
    execFileSync("tar", ["-xf", tempZip, "-C", pluginDir]);
  } finally {
    fs.rmSync(tempZip, { force: true });
  }
  return { action: "APPLY", detail: `плагин ${pluginId} ${update.version} установлен` };
}

function disabledPluginsPath(configDir) {
  return path.join(configDir, "disabled_plugins.txt");
}

function ensureEnabled(configDir, id, apply) {
  const file = disabledPluginsPath(configDir);
  if (!fs.existsSync(file)) return { action: "OK", detail: `${id} не заблокирован` };
  const lines = fs.readFileSync(file, "utf8").split(/\r?\n/).filter((line) => line.trim() !== "");
  if (!lines.includes(id)) return { action: "OK", detail: `${id} не заблокирован` };
  if (!apply) return { action: "PLAN", detail: `снять ${id} из disabled_plugins.txt` };
  fs.copyFileSync(file, `${file}.bak-${timestamp()}`);
  const kept = lines.filter((line) => line !== id);
  fs.writeFileSync(file, kept.length ? `${kept.join("\n")}\n` : "");
  return { action: "APPLY", detail: `${id} включён` };
}

async function main() {
  const options = parseArgs(process.argv.slice(2));
  if (options.help) {
    process.stdout.write(HELP);
    return;
  }
  const projects = options.projects.length ? options.projects : [process.cwd()];
  const ide = detectIde(options);
  const configDir = detectConfigDir(ide, options);
  const pluginIds = options.plugins
    ? options.pluginIds.length
      ? options.pluginIds
      : DEFAULT_PLUGINS.map((plugin) => String(plugin.id))
    : [];

  const report = {
    ide: { home: ide.home, name: ide.name, version: ide.version, build: `${ide.productCode}-${ide.buildNumber}` },
    config_dir: configDir,
    mode: options.check ? "check" : options.apply ? "apply" : "plan",
    projects: [],
    results: [],
    ok: true,
  };

  if (options.apply && !options.allowRunning && ideRunning(ide)) {
    throw new Error(`${ide.name} запущена: закройте IDE, иначе она перезапишет конфигурацию`);
  }

  const results = report.results;
  for (const project of projects) {
    const sdk = detectSdk(project);
    const entry = { project, sdk: sdk ? sdk.name : null, files: [] };
    report.projects.push(entry);
    if (!sdk) {
      results.push({ target: project, action: "MISSING", detail: "нет .venv (нужен VENV BLOCKED-стоп вместо догадки)" });
      report.ok = false;
      continue;
    }
    for (const item of planProject(project, sdk, ide)) {
      const relative = path.relative(project, item.file);
      const exists = fs.existsSync(item.file);
      const current = exists ? fs.readFileSync(item.file, "utf8") : "";
      const same = exists && (item.verify ? item.verify(current) : current === item.content);
      entry.files.push(relative);
      if (same) {
        results.push({ target: relative, action: "OK", detail: "совпадает" });
      } else if (!options.apply) {
        results.push({
          target: relative,
          action: "PLAN",
          detail: exists ? (item.verify ? "обновить подключения" : "обновить") : "создать",
        });
        report.ok = report.ok && !options.check;
      } else {
        fs.mkdirSync(path.dirname(item.file), { recursive: true });
        if (exists && !item.verify) fs.copyFileSync(item.file, `${item.file}.bak-${timestamp()}`);
        fs.writeFileSync(item.file, item.content);
        results.push({ target: relative, action: "APPLY", detail: exists ? "обновлён" : "создан" });
      }
    }
    results.push({ target: `SDK ${sdk.name}`, ...ensureSdk(configDir, sdk, project, options.apply && !options.check) });
  }

  for (const id of pluginIds) {
    const pluginResult = await ensurePlugin(ide, configDir, id, options.apply && !options.check);
    results.push({ target: `plugin ${id}`, ...pluginResult });
    results.push({ target: `disabled_plugins ${id}`, ...ensureEnabled(configDir, id, options.apply && !options.check) });
  }

  for (const result of results) {
    if (result.action === "PLAN" && options.check) report.ok = false;
    if (result.action === "MISSING") report.ok = false;
  }

  if (options.json) {
    process.stdout.write(`${JSON.stringify(report, null, 2)}\n`);
  } else {
    process.stdout.write(`IDE: ${report.ide.name} ${report.ide.version} (${report.ide.build})\n`);
    process.stdout.write(`Конфигурация: ${configDir}\n`);
    process.stdout.write(`Режим: ${report.mode}\n`);
    for (const result of results) {
      process.stdout.write(`  ${result.action.padEnd(7)} ${result.target} — ${result.detail}\n`);
    }
    process.stdout.write(report.ok ? "\nСостояние: PASS\n" : "\nСостояние: DRIFT\n");
  }
  process.exitCode = report.ok ? 0 : 1;
}

main().catch((error) => {
  process.stderr.write(`ОШИБКА: ${error.message}\n`);
  process.exitCode = 2;
});
