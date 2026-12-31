const path = require("node:path");

function pathModuleFor(root) {
  return /^[A-Za-z]:[\\/]/.test(root) || /^\\\\[^\\]+\\[^\\]+/.test(root)
    ? path.win32
    : path;
}

function normalizedComparable(value, pathModule) {
  const normalized = pathModule.resolve(value);
  return pathModule === path.win32 ? normalized.toLowerCase() : normalized;
}

function isInside(targetPath, rootPath, pathModule) {
  const target = normalizedComparable(targetPath, pathModule);
  const root = normalizedComparable(rootPath, pathModule);
  return target === root || target.startsWith(`${root}${pathModule.sep}`);
}

function isExampleFile(filePath, pathModule) {
  return pathModule.basename(filePath).toLowerCase().endsWith(".example");
}

function isForbiddenSecret(filePath, policy, pathModule) {
  if (isExampleFile(filePath, pathModule)) {
    return false;
  }

  const normalized = filePath.toLowerCase();
  const basename = pathModule.basename(normalized);
  return (
    policy.forbiddenSecretBasenames.some(
      (candidate) => basename === candidate.toLowerCase(),
    ) ||
    policy.forbiddenSecretSuffixes.some((suffix) =>
      basename.endsWith(suffix.toLowerCase()),
    ) ||
    policy.forbiddenSecretFragments.some((fragment) =>
      normalized.includes(fragment.toLowerCase()),
    )
  );
}

function denied(zoneId, zone, reason, absolutePath) {
  return {
    allowed: false,
    zone: zoneId,
    access: zone?.access || null,
    reason,
    absolutePath,
  };
}

function classifyPathAccess(
  { zoneId, targetPath, operation },
  resolvedConfig,
) {
  const zone = resolvedConfig.zones[zoneId];
  if (!zone) {
    return denied(zoneId, null, "zone is not mapped", String(targetPath || ""));
  }

  const pathModule = pathModuleFor(zone.root);
  const absolutePath = pathModule.isAbsolute(targetPath)
    ? pathModule.normalize(targetPath)
    : pathModule.resolve(zone.root, targetPath);

  if (!isInside(absolutePath, zone.root, pathModule)) {
    return denied(zoneId, zone, "path is outside mapped zone", absolutePath);
  }
  if (isForbiddenSecret(absolutePath, resolvedConfig.policy, pathModule)) {
    return denied(zoneId, zone, "forbidden secret path", absolutePath);
  }
  if (operation === "read") {
    return {
      allowed: true,
      zone: zoneId,
      access: zone.access,
      reason: "read is allowed",
      absolutePath,
    };
  }
  if (
    operation === "write" &&
    (zone.access === "read-write" || zone.access === "full")
  ) {
    return {
      allowed: true,
      zone: zoneId,
      access: zone.access,
      reason: "write is allowed",
      absolutePath,
    };
  }
  if (
    operation === "update" &&
    normalizedComparable(absolutePath, pathModule) ===
      normalizedComparable(zone.root, pathModule)
  ) {
    return {
      allowed: true,
      zone: zoneId,
      access: zone.access,
      reason: "repository root update is allowed",
      absolutePath,
    };
  }

  return denied(
    zoneId,
    zone,
    `workspace is ${zone.access}`,
    absolutePath,
  );
}

module.exports = {
  classifyPathAccess,
};
