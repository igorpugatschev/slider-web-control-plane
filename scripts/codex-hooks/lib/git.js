const { spawnSync } = require("node:child_process");

function parseGitStatusBranchLine(line) {
  if (!line.startsWith("## ")) {
    throw new Error(`Некорректная строка git branch status: ${line}`);
  }

  const branchPart = line.slice(3).split("...")[0].trim();
  if (branchPart.startsWith("HEAD")) {
    return "HEAD";
  }
  if (branchPart.startsWith("No commits yet on ")) {
    return branchPart.slice("No commits yet on ".length);
  }
  if (branchPart.startsWith("Initial commit on ")) {
    return branchPart.slice("Initial commit on ".length);
  }
  return branchPart;
}

function decodeGitStatusPath(filePath) {
  if (
    filePath.length >= 2 &&
    filePath.startsWith('"') &&
    filePath.endsWith('"')
  ) {
    return filePath
      .slice(1, -1)
      .replace(/\\"/g, '"')
      .replace(/\\\\/g, "\\");
  }
  return filePath;
}

function parseGitStatusChanges(lines) {
  return lines
    .map((line) => {
      const pathPart = line.slice(3).trim();
      const marker = " -> ";
      const parsedPath = pathPart.includes(marker)
        ? pathPart.slice(pathPart.lastIndexOf(marker) + marker.length)
        : pathPart;
      return decodeGitStatusPath(parsedPath);
    })
    .filter(Boolean);
}

function parseStagedFiles(stdout) {
  return stdout.trim().split(/\r?\n/).filter(Boolean);
}

function runGit(repoPath, args) {
  const result = spawnSync("git", args, {
    cwd: repoPath,
    encoding: "utf8",
    shell: false,
    // Разбор вывода не зависит от локали хоста: git печатает стабильные
    // английские сообщения (например, "No commits yet on <branch>").
    env: { ...process.env, LC_ALL: "C", LANG: "C", LANGUAGE: "C" },
  });
  if (result.error) {
    throw result.error;
  }
  if (result.status !== 0) {
    throw new Error(
      result.stderr.trim() ||
        result.stdout.trim() ||
        `git ${args.join(" ")} завершился с ошибкой`,
    );
  }
  return result.stdout;
}

function getGitStatus(repoPath) {
  const raw = runGit(repoPath, ["status", "--short", "--branch"]);
  const lines = raw.trim().split(/\r?\n/).filter(Boolean);
  return {
    branch: lines.length > 0 ? parseGitStatusBranchLine(lines[0]) : null,
    changes: parseGitStatusChanges(lines.slice(1)),
    raw,
  };
}

function getStagedFiles(repoPath) {
  return parseStagedFiles(
    runGit(repoPath, ["diff", "--cached", "--name-only"]),
  );
}

module.exports = {
  decodeGitStatusPath,
  getGitStatus,
  getStagedFiles,
  parseGitStatusBranchLine,
  parseGitStatusChanges,
  parseStagedFiles,
};
