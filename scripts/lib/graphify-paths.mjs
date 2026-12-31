// Исходники принадлежат worktree; хранилище — общему checkout, а не cwd клиента.
import fs from "node:fs";
import path from "node:path";
import crypto from "node:crypto";
import { execFileSync } from "node:child_process";

export function graphifyRoots(root, declaration) {
  root = path.resolve(root);
  let commonRoot = root;
  // Вне Git допустимы конфигурационные fixtures и подготовка нового окружения.
  if (fs.existsSync(path.join(root, ".git"))) {
    const common = execFileSync("git", ["-C", root, "rev-parse", "--path-format=absolute", "--git-common-dir"], {
      encoding: "utf8", windowsHide: true,
    }).trim();
    if (path.basename(common) !== ".git") throw new Error("GRAPHIFY BLOCKED: неподдерживаемый общий Git-каталог");
    commonRoot = path.dirname(common);
    root = fs.realpathSync.native(root);
    commonRoot = fs.realpathSync.native(commonRoot);
  }
  return { root, commonRoot, indexRoot: path.resolve(commonRoot, declaration.workspace_directory) };
}

export function graphifyRepositoryPaths(name, root, declaration) {
  if (!declaration.repositories.includes(name) || path.basename(name) !== name || name.includes("..")) {
    throw new Error("Репозиторий не входит в разрешённый workspace");
  }
  const roots = graphifyRoots(root, declaration);
  const ownRepository = name === path.basename(roots.commonRoot);
  const source = ownRepository ? roots.root : path.resolve(roots.commonRoot, declaration.workspace_root, name);
  let projectPath = path.join(roots.indexRoot, name);
  if (ownRepository && roots.root !== roots.commonRoot) {
    const slot = crypto.createHash("sha256").update(source).digest("hex").slice(0, 24);
    projectPath = path.join(projectPath, "worktrees", slot);
  }
  return { source, projectPath, graph: path.join(projectPath, declaration.project_graph_directory, "graph.json") };
}
