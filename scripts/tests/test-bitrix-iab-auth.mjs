import assert from "node:assert/strict";
import { test } from "node:test";

import {
  authenticateBitrixIab,
  parseBitrixTaskUrl,
} from "../bitrix-iab-auth.mjs";


function createLocator({ visible = true } = {}) {
  return {
    values: [],
    presses: [],
    async count() {
      return visible ? 1 : 0;
    },
    async all() {
      return visible ? [this] : [];
    },
    async fill(value) {
      this.values.push(value);
    },
    async isVisible() {
      return visible;
    },
    async press(value) {
      this.presses.push(value);
    },
  };
}


test("parseBitrixTaskUrl допускает только карточки Slider AI", () => {
  const target = parseBitrixTaskUrl(
    "https://tracker.example.internal/workgroups/group/16/"
      + "tasks/task/view/24182/",
  );

  assert.equal(target.taskId, 24182);
  const personalTarget = parseBitrixTaskUrl(
    "https://tracker.example.internal/company/personal/user/7768/"
      + "tasks/task/view/27898/",
  );
  assert.deepEqual(personalTarget, {
    taskId: 27898,
    canonicalUrl: (
      "https://tracker.example.internal/workgroups/group/16/"
      + "tasks/task/view/27898/"
    ),
  });
  assert.throws(
    () => parseBitrixTaskUrl("https://evil.example/tasks/task/view/24182/"),
    /BITRIX URL/,
  );
});


test("authenticateBitrixIab авторизует текущую IAB-вкладку без раскрытия credentials", async () => {
  const login = createLocator();
  const password = createLocator();
  const next = createLocator({ visible: false });
  let currentUrl = "https://auth2.bitrix24.net/passport/";
  const navigations = [];
  const tab = {
    async goto(url) {
      navigations.push(url);
      currentUrl = navigations.length === 1
        ? "https://auth2.bitrix24.net/passport/"
        : url;
    },
    async url() {
      return currentUrl;
    },
    playwright: {
      locator(selector) {
        return selector.includes("USER_LOGIN") ? login : password;
      },
      getByRole() {
        return next;
      },
      async waitForLoadState() {},
    },
  };

  const result = await authenticateBitrixIab({
    tab,
    taskUrl: (
      "https://tracker.example.internal/workgroups/group/16/"
      + "tasks/task/view/24182/"
    ),
    credentials: {
      login: "qa@example.test",
      password: "private-password",
    },
  });

  assert.deepEqual(result, {
    status: "BITRIX IAB AUTH READY",
    taskId: 24182,
    url: (
      "https://tracker.example.internal/workgroups/group/16/"
      + "tasks/task/view/24182/"
    ),
  });
  assert.deepEqual(login.values, ["qa@example.test"]);
  assert.deepEqual(password.values, ["private-password"]);
  assert.deepEqual(password.presses, ["Enter"]);
  assert.equal(JSON.stringify(result).includes("private-password"), false);
  assert.equal(navigations.length, 2);
});


test("authenticateBitrixIab не передаёт credentials неизвестному redirect host", async () => {
  const login = createLocator();
  const password = createLocator();
  const tab = {
    async goto() {},
    async url() {
      return "https://evil.example/passport/";
    },
    playwright: {
      locator(selector) {
        return selector.includes("USER_LOGIN") ? login : password;
      },
      getByRole() {
        return createLocator({ visible: false });
      },
      async waitForLoadState() {},
    },
  };

  await assert.rejects(
    authenticateBitrixIab({
      tab,
      taskUrl: (
        "https://tracker.example.internal/workgroups/group/16/"
        + "tasks/task/view/24182/"
      ),
      credentials: {
        login: "qa@example.test",
        password: "private-password",
      },
    }),
    /redirect host/,
  );
  assert.deepEqual(login.values, []);
  assert.deepEqual(password.values, []);
});
