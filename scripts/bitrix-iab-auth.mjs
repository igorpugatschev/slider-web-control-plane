import { readFile } from "node:fs/promises";
import path from "node:path";


const PORTAL_HOST = "tracker.example.internal";
const CORPORATE_AUTH_HOST = "auth2.bitrix24.net";
const SLIDER_GROUP_ID = 16;
const LOGIN_SELECTOR = [
  'input[name="USER_LOGIN"]',
  'input[name="login"]',
  'input[type="email"]',
  'input[autocomplete="username"]',
].join(", ");
const PASSWORD_SELECTOR = [
  'input[name="USER_PASSWORD"]',
  'input[name="password"]',
  'input[type="password"]',
  'input[autocomplete="current-password"]',
].join(", ");


class BitrixIabAuthError extends Error {
  constructor(message) {
    super(message);
    this.name = "BitrixIabAuthError";
  }
}


export function parseBitrixTaskUrl(url) {
  let parsed;
  try {
    parsed = new URL(url);
  } catch {
    throw new BitrixIabAuthError(
      "BITRIX URL запрещён read-only allowlist",
    );
  }
  const taskPaths = [
    new RegExp(
      `^/workgroups/group/${SLIDER_GROUP_ID}/tasks/task/view/(\\d+)/?$`,
    ),
    /^\/company\/personal\/user\/\d+\/tasks\/task\/view\/(\d+)\/?$/,
  ];
  const match = taskPaths
    .map((pattern) => pattern.exec(parsed.pathname))
    .find(Boolean);
  if (
    parsed.protocol !== "https:"
    || parsed.hostname !== PORTAL_HOST
    || parsed.search
    || parsed.hash
    || match === null
  ) {
    throw new BitrixIabAuthError(
      "BITRIX URL запрещён read-only allowlist",
    );
  }
  const taskId = Number(match[1]);
  return {
    taskId,
    canonicalUrl: (
      `https://${PORTAL_HOST}/workgroups/group/${SLIDER_GROUP_ID}/`
      + `tasks/task/view/${taskId}/`
    ),
  };
}


function parseEnv(contents) {
  const values = {};
  for (const sourceLine of contents.split(/\r?\n/)) {
    const line = sourceLine.trim();
    if (!line || line.startsWith("#")) continue;
    const separator = line.indexOf("=");
    if (separator <= 0) continue;
    const key = line.slice(0, separator).trim().replace(/^export\s+/, "");
    let value = line.slice(separator + 1).trim();
    if (
      value.length >= 2
      && (
        (value.startsWith('"') && value.endsWith('"'))
        || (value.startsWith("'") && value.endsWith("'"))
      )
    ) {
      value = value.slice(1, -1);
    }
    values[key] = value;
  }
  return values;
}


async function loadBitrixCredentials(
  envPath = path.resolve(".env"),
) {
  let contents;
  try {
    contents = await readFile(envPath, "utf8");
  } catch {
    throw new BitrixIabAuthError(
      "BITRIX CREDENTIALS BLOCKED: локальный .env недоступен",
    );
  }
  const values = parseEnv(contents);
  const login = String(values.bitrix24_login || "").trim();
  const password = String(values.bitrix24_password || "");
  if (!login || !password) {
    throw new BitrixIabAuthError(
      "BITRIX CREDENTIALS BLOCKED: нужны bitrix24_login и bitrix24_password",
    );
  }
  return { login, password };
}


function isExactTaskUrl(url, taskId) {
  try {
    return parseBitrixTaskUrl(url).taskId === taskId;
  } catch {
    return false;
  }
}


function isAllowedCorporateAuthUrl(url) {
  let parsed;
  try {
    parsed = new URL(url);
  } catch {
    return false;
  }
  if (parsed.protocol !== "https:") return false;
  if (parsed.hostname === CORPORATE_AUTH_HOST) return true;
  return (
    parsed.hostname === PORTAL_HOST
    && (
      parsed.pathname.includes("/auth/")
      || parsed.pathname.includes("/passport/")
    )
  );
}


async function singleVisible(playwright, selector, description) {
  const candidates = await playwright.locator(selector).all();
  const visible = [];
  for (const candidate of candidates) {
    if (await candidate.isVisible()) visible.push(candidate);
  }
  if (visible.length !== 1) {
    throw new BitrixIabAuthError(
      `BITRIX IAB AUTH BLOCKED: ${description}, `
      + `visible candidates=${visible.length}`,
    );
  }
  return visible[0];
}


export async function authenticateBitrixIab({
  tab,
  taskUrl,
  envPath = path.resolve(".env"),
  credentials,
}) {
  const target = parseBitrixTaskUrl(taskUrl);
  await tab.goto(target.canonicalUrl);
  let currentUrl = String(await tab.url() || "");
  if (!isExactTaskUrl(currentUrl, target.taskId)) {
    if (!isAllowedCorporateAuthUrl(currentUrl)) {
      throw new BitrixIabAuthError(
        "BITRIX IAB AUTH BLOCKED: запрещённый redirect host",
      );
    }
    const secret = credentials || await loadBitrixCredentials(envPath);
    const login = await singleVisible(
      tab.playwright,
      LOGIN_SELECTOR,
      "поле логина не определено однозначно",
    );
    await login.fill(secret.login);

    const next = tab.playwright.getByRole("button", {
      name: "Далее",
      exact: true,
    });
    if (await next.count() === 1 && await next.isVisible()) {
      await next.click();
    }

    const password = await singleVisible(
      tab.playwright,
      PASSWORD_SELECTOR,
      "поле пароля не определено однозначно",
    );
    await password.fill(secret.password);
    await password.press("Enter");
    await tab.playwright.waitForLoadState({
      state: "domcontentloaded",
      timeoutMs: 30_000,
    });
    await tab.goto(target.canonicalUrl);
    currentUrl = String(await tab.url() || "");
  }
  if (!isExactTaskUrl(currentUrl, target.taskId)) {
    throw new BitrixIabAuthError(
      "BITRIX IAB AUTH BLOCKED: сессия не подтверждена на exact task URL",
    );
  }
  return {
    status: "BITRIX IAB AUTH READY",
    taskId: target.taskId,
    url: target.canonicalUrl,
  };
}
