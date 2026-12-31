import assert from "node:assert/strict";
import test from "node:test";
import { isForbiddenSecretPath, suspiciousAddedLines } from "../check-control-plane-secrets.mjs";

test("запрещает secret/env/key paths независимо от каталога", () => {
  for (const file of [".secret", "nested/.env", "keys/private.pem", "auth.json", "x/client.key"]) {
    assert.equal(isForbiddenSecretPath(file), true, file);
  }
  assert.equal(isForbiddenSecretPath("configs/env.example"), false);
});

test("находит credential URL и похожее на реальный secret присваивание", () => {
  const findings = suspiciousAddedLines([
    "+https://user:" + "plain-password@example.test/path",
    "+API_KEY" + "=abcdefghijklmnopqrstuvwxyz123456",
    "+API_KEY=<set-locally>",
  ].join("\n"));
  assert.equal(findings.length, 2);
});

test("не возвращает содержимое найденного секрета", () => {
  const findings = suspiciousAddedLines("+ACCESS_TOKEN" + "=abcdefghijklmnopqrstuvwxyz123456");
  assert.equal(findings.length, 1);
  assert.doesNotMatch(findings[0], /abcdefghijklmnopqrstuvwxyz/);
});
