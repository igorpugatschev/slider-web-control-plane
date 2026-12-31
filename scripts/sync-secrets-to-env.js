#!/usr/bin/env node

const fs = require("fs");
const os = require("os");
const path = require("path");

function parseArgs(argv) {
  const envPathIndex = argv.indexOf("--env-path");
  if (envPathIndex !== -1) {
    const value = argv[envPathIndex + 1];
    if (!value) {
      throw new Error("--env-path requires a value");
    }
    return { envPath: value };
  }
  return { envPath: process.env.CODEXCLI_SECRETS_ENV || path.join(os.homedir(), ".codex", "local-secrets.env") };
}

function readText(filePath) {
  try {
    return fs.readFileSync(filePath, "utf8");
  } catch {
    return "";
  }
}

function readBase64(filePath) {
  try {
    return fs.readFileSync(filePath).toString("base64");
  } catch {
    return "";
  }
}

function upsert(envText, key, value, source) {
  if (!value) return envText;

  const assignment = `${key}=${value}`;
  const keyRegex = new RegExp(`^${key}=.*$`, "m");

  if (keyRegex.test(envText)) {
    return envText.replace(keyRegex, assignment);
  }

  const prefix = envText.endsWith("\n") ? "" : "\n";
  return `${envText}${prefix}# source: ${source}\n${assignment}\n`;
}

const { envPath } = parseArgs(process.argv.slice(2));
let env = readText(envPath);

if (!env) {
  env = [
    "# Локальное хранилище секретов для этого системного workspace.",
    "# Не коммитить. Не копировать значения в отчеты и Markdown-документы.",
    "# Формат:",
    "# ИМЯ_СЕКРЕТА=значение",
    "",
  ].join("\n");
}

const fileSecrets = [
  {
    key: "CODEX_AUTH_JSON_B64",
    source: "/home/qa/.codex/auth.json",
  },
  {
    key: "SSH_ID_ED25519_B64",
    source: "/home/qa/.ssh/id_ed25519",
  },
  {
    key: "GITLAB_RUNNER_CONFIG_TOML_B64",
    source: "/home/qa/.gitlab-runner/config.toml",
  },
  {
    key: "DOCKER_CONFIG_JSON_B64",
    source: "/home/qa/.docker/config.json",
  },
];

for (const item of fileSecrets) {
  env = upsert(env, item.key, readBase64(item.source), item.source);
}

fs.mkdirSync(path.dirname(envPath), { recursive: true });
fs.writeFileSync(envPath, env);
fs.chmodSync(envPath, 0o600);

const variableCount = env
  .split(/\r?\n/)
  .filter((line) => /^[A-Za-z_][A-Za-z0-9_]*=/.test(line)).length;

console.log(`Синхронизация завершена. Переменных в локальном vault: ${variableCount}`);
console.log(`Vault: ${envPath}`);
