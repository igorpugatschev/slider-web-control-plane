const assert = require("node:assert/strict");
const test = require("node:test");

const { classifyPathAccess } = require("../../codex-hooks/lib/path-policy.js");

const resolvedConfig = {
  policy: {
    forbiddenSecretBasenames: [".env", ".env.local", "auth.json"],
    forbiddenSecretSuffixes: [".pem", ".key"],
    forbiddenSecretFragments: ["token", "secret"],
  },
  profilePath: "C:\\Profiles\\slider-diagram.windows.json",
  zones: {
    codexCli: {
      root: "C:\\Work\\slider-web-control-plane",
      access: "read-write",
      requiredAtPreTask: true,
    },
    chartsAutotests: {
      root: "C:\\Work\\charts-autotests",
      access: "full",
      requiredAtPreTask: false,
    },
    sliderChartsMsOffice: {
      root: "C:\\Work\\slider-charts-ms-office",
      access: "read-only-update-only",
      requiredAtPreTask: false,
    },
    sliderChartsCore: {
      root: "C:\\Work\\slider-charts-core",
      access: "read-only-update-only",
      requiredAtPreTask: false,
    },
  },
};

const cases = [
  ["write внутри codexCli разрешён", "codexCli", "docs\\x.md", "write", true],
  [
    "write внутри chartsAutotests разрешён",
    "chartsAutotests",
    "tests\\x.py",
    "write",
    true,
  ],
  [
    "write внутри sliderChartsCore запрещён",
    "sliderChartsCore",
    "src\\x.cs",
    "write",
    false,
  ],
  [
    "update exact root sliderChartsCore разрешён",
    "sliderChartsCore",
    ".",
    "update",
    true,
  ],
  [
    "update отдельного файла sliderChartsCore запрещён",
    "sliderChartsCore",
    "src\\x.cs",
    "update",
    false,
  ],
  [
    "write внутри sliderChartsMsOffice запрещён",
    "sliderChartsMsOffice",
    "src\\x.cs",
    "write",
    false,
  ],
  [
    "relative traversal запрещён",
    "codexCli",
    "..\\..\\outside.txt",
    "write",
    false,
  ],
  [
    "absolute path вне mapped root запрещён",
    "codexCli",
    "C:\\Outside\\x.md",
    "write",
    false,
  ],
  [
    "forbidden secret запрещён",
    "codexCli",
    "local\\.env",
    "write",
    false,
  ],
  [
    "example secret schema разрешён",
    "codexCli",
    "configs\\auth.json.example",
    "write",
    true,
  ],
];

for (const [name, zoneId, targetPath, operation, expected] of cases) {
  test(name, () => {
    const result = classifyPathAccess(
      { zoneId, targetPath, operation },
      resolvedConfig,
    );

    assert.equal(result.allowed, expected);
    assert.equal(result.zone, zoneId);
    assert.equal(typeof result.reason, "string");
    assert.equal(typeof result.absolutePath, "string");
  });
}

test("unmapped zone запрещена типизированным результатом", () => {
  const result = classifyPathAccess(
    { zoneId: "unknown", targetPath: "x", operation: "read" },
    resolvedConfig,
  );

  assert.equal(result.allowed, false);
  assert.equal(result.zone, "unknown");
  assert.equal(result.reason, "zone is not mapped");
});
