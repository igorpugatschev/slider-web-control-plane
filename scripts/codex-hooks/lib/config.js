const fs = require("node:fs");
const path = require("node:path");

const ACCESS_MODES = new Set([
  "read-write",
  "full",
  "read-only-update-only",
]);

class HookConfigError extends Error {
  constructor(code, message) {
    super(message);
    this.name = "HookConfigError";
    this.code = code;
  }
}

function readJson(filePath, code) {
  try {
    return JSON.parse(fs.readFileSync(filePath, "utf8"));
  } catch (error) {
    throw new HookConfigError(code, `${code}: ${error.message}`);
  }
}

function isObject(value) {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

function isPlaceholder(value) {
  return typeof value === "string" && /^__SET_LOCAL_[A-Z0-9_]+__$/.test(value);
}

function isWindowsAbsolute(value) {
  return /^[A-Za-z]:[\\/]/.test(value) || /^\\\\[^\\]+\\[^\\]+/.test(value);
}

function isAbsoluteLocalPath(value) {
  return path.isAbsolute(value) || isWindowsAbsolute(value);
}

function normalizeLocalPath(value) {
  return isWindowsAbsolute(value) ? path.win32.normalize(value) : path.resolve(value);
}

function validatePolicy(policy) {
  if (
    !isObject(policy) ||
    policy.version !== 2 ||
    !isObject(policy.zones) ||
    !isObject(policy.phases)
  ) {
    throw new HookConfigError(
      "TRACKED_POLICY_MALFORMED",
      "TRACKED_POLICY_MALFORMED: неверная структура policy",
    );
  }

  for (const [zoneId, zone] of Object.entries(policy.zones)) {
    if (!isObject(zone) || !ACCESS_MODES.has(zone.access)) {
      throw new HookConfigError(
        "TRACKED_POLICY_MALFORMED",
        `TRACKED_POLICY_MALFORMED: неизвестный access зоны ${zoneId}`,
      );
    }
  }

  return policy;
}

function loadTrackedPolicy(policyPath) {
  return validatePolicy(readJson(policyPath, "TRACKED_POLICY_MALFORMED"));
}

function loadHostProfile(profilePath, { allowPlaceholders = false } = {}) {
  const profile = readJson(profilePath, "HOST_PROFILE_MALFORMED");
  if (profile.version !== 1 || !isObject(profile.zones)) {
    throw new HookConfigError(
      "HOST_PROFILE_MALFORMED",
      "HOST_PROFILE_MALFORMED: неверная структура host profile",
    );
  }

  for (const [zoneId, zone] of Object.entries(profile.zones)) {
    if (!isObject(zone) || typeof zone.path !== "string" || !zone.path) {
      throw new HookConfigError(
        "HOST_PROFILE_MALFORMED",
        `HOST_PROFILE_MALFORMED: не задан path зоны ${zoneId}`,
      );
    }
    if (isPlaceholder(zone.path) && !allowPlaceholders) {
      throw new HookConfigError(
        "HOST_PROFILE_PLACEHOLDER",
        `HOST_PROFILE_PLACEHOLDER: зона ${zoneId} не настроена`,
      );
    }
    if (!isPlaceholder(zone.path) && !isAbsoluteLocalPath(zone.path)) {
      throw new HookConfigError(
        "HOST_PROFILE_MALFORMED",
        `HOST_PROFILE_MALFORMED: path зоны ${zoneId} не абсолютный`,
      );
    }
  }

  return { ...profile, profilePath };
}

function resolveProfilePath(cliPath, repoRoot) {
  if (cliPath) {
    return cliPath;
  }
  const pathModule = isWindowsAbsolute(repoRoot) ? path.win32 : path;
  return pathModule.join(
    repoRoot,
    ".codex-hook-local",
    "slider-diagram.windows.json",
  );
}

function mergePolicyWithProfile(policy, profile) {
  validatePolicy(policy);
  if (!isObject(profile) || profile.version !== 1 || !isObject(profile.zones)) {
    throw new HookConfigError(
      "HOST_PROFILE_MALFORMED",
      "HOST_PROFILE_MALFORMED: zones должен быть объектом",
    );
  }

  const zones = {};
  for (const [zoneId, profileZone] of Object.entries(profile.zones)) {
    const policyZone = policy.zones[zoneId];
    if (!policyZone || !isObject(profileZone) || typeof profileZone.path !== "string") {
      throw new HookConfigError(
        "HOST_PROFILE_MALFORMED",
        `HOST_PROFILE_MALFORMED: неизвестная или неверная зона ${zoneId}`,
      );
    }
    if (isPlaceholder(profileZone.path)) {
      throw new HookConfigError(
        "HOST_PROFILE_PLACEHOLDER",
        `HOST_PROFILE_PLACEHOLDER: зона ${zoneId} не настроена`,
      );
    }
    if (!isAbsoluteLocalPath(profileZone.path)) {
      throw new HookConfigError(
        "HOST_PROFILE_MALFORMED",
        `HOST_PROFILE_MALFORMED: path зоны ${zoneId} не абсолютный`,
      );
    }
    zones[zoneId] = {
      root: normalizeLocalPath(profileZone.path),
      access: policyZone.access,
      requiredAtPreTask: policyZone.requiredAtPreTask === true,
    };
  }

  return {
    policy,
    profilePath: profile.profilePath || null,
    zones,
  };
}

module.exports = {
  HookConfigError,
  loadHostProfile,
  loadTrackedPolicy,
  mergePolicyWithProfile,
  resolveProfilePath,
};
