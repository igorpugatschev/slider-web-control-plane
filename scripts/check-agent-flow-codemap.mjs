#!/usr/bin/env node
import "./generate-agent-flow-codemap.mjs";
import { spawnSync } from "node:child_process";
import { fileURLToPath } from "node:url";

// fileURLToPath обязателен: .pathname на Windows даёт "/C:/..." и ломает запуск.
const result = spawnSync(process.execPath, [fileURLToPath(new URL("./generate-agent-flow-codemap.mjs", import.meta.url)), "--check"], { stdio: "inherit" });
process.exit(result.status ?? 1);
