function redact(message) {
  return String(message)
    .replace(/\b(password|token|secret)\b\s*[:=]\s*\S+/gi, "[REDACTED]")
    .replace(/\b(?:token-value|password-value|secret-value)\b/gi, "[REDACTED]");
}

function createReport(phase) {
  const entries = [];
  return {
    phase,
    entries,
    pass(check, message) {
      entries.push({ level: "PASS", check, message: redact(message) });
    },
    warn(check, message) {
      entries.push({ level: "WARN", check, message: redact(message) });
    },
    fail(check, message) {
      entries.push({ level: "FAIL", check, message: redact(message) });
    },
  };
}

function hasFailures(report) {
  return report.entries.some((entry) => entry.level === "FAIL");
}

function renderReport(report) {
  const lines = [`Codex Hook phase: ${report.phase}`];
  for (const entry of report.entries) {
    lines.push(
      `${entry.level} ${entry.check}: ${redact(entry.message)}`,
    );
  }
  return `${lines.join("\n")}\n`;
}

module.exports = {
  createReport,
  hasFailures,
  renderReport,
};
