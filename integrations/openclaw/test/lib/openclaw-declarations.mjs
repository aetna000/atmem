/**
 * Fetch the declarations of the pinned OpenClaw release for the hook-context
 * compatibility test, without installing OpenClaw.
 *
 * The bridge never imports OpenClaw at build or run time (its host types are
 * kept local in src/types.ts). The only consumer is test/hook-context-compat.mjs,
 * which reads package.json and the .d.ts files. Installing the full package
 * would pull its bundled npm, tar, undici and their install scripts into the
 * bridge's dev tree for nothing. Instead: `npm pack` the exact version (runs no
 * scripts), check the tarball against the registry's published integrity, and
 * keep only package.json and declaration files.
 */
import { createHash } from "node:crypto";
import { execFileSync } from "node:child_process";
import { cpSync, existsSync, mkdirSync, mkdtempSync, readdirSync, readFileSync, rmSync, statSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";

const bridgeRoot = path.resolve(import.meta.dirname, "..", "..");
const npm = process.platform === "win32" ? "npm.cmd" : "npm";

export function pinnedVersion() {
  const manifest = JSON.parse(readFileSync(path.join(bridgeRoot, "package.json"), "utf8"));
  const version = manifest.config?.openclawDeclarations;
  if (!/^\d{4}\.\d+\.\d+(?:-[0-9A-Za-z.]+)?$/.test(version ?? "")) {
    throw new Error("package.json config.openclawDeclarations must name an exact OpenClaw version");
  }
  return version;
}

/** Directory to search from; resolveOpenClawDir() finds node_modules/openclaw under it. */
export function declarationsRoot(version = pinnedVersion()) {
  return path.join(bridgeRoot, ".openclaw-declarations", version);
}

const DECLARATION = /\.d\.(?:ts|mts|cts)$/;

function copyDeclarations(from, to) {
  for (const entry of readdirSync(from)) {
    const source = path.join(from, entry);
    const target = path.join(to, entry);
    if (statSync(source).isDirectory()) copyDeclarations(source, target);
    else if (DECLARATION.test(entry) || (entry === "package.json" && from.endsWith(`${path.sep}package`))) {
      mkdirSync(path.dirname(target), { recursive: true });
      cpSync(source, target);
    }
  }
}

export function ensureDeclarations(version = pinnedVersion()) {
  const root = declarationsRoot(version);
  const target = path.join(root, "node_modules", "openclaw");
  const marker = path.join(root, "provenance.json");
  if (existsSync(marker) && existsSync(path.join(target, "package.json"))) return root;

  const expected = execFileSync(npm, ["view", `openclaw@${version}`, "dist.integrity"], { encoding: "utf8", shell: process.platform === "win32" }).trim();
  if (!expected.startsWith("sha512-")) throw new Error(`no sha512 integrity published for openclaw@${version}`);
  const work = mkdtempSync(path.join(tmpdir(), "openclaw-decl-"));
  try {
    const file = execFileSync(npm, ["pack", `openclaw@${version}`, "--pack-destination", work, "--silent"], { encoding: "utf8", shell: process.platform === "win32" }).trim().split(/\r?\n/).pop();
    const archive = path.join(work, file);
    const actual = "sha512-" + createHash("sha512").update(readFileSync(archive)).digest("base64");
    if (actual !== expected) throw new Error(`openclaw@${version} tarball integrity mismatch`);
    const extracted = path.join(work, "x");
    mkdirSync(extracted);
    // Relative paths: GNU tar (e.g. Git Bash on Windows) reads "C:\..." as a remote host.
    execFileSync("tar", ["-xzf", path.basename(archive), "-C", "x"], { cwd: work });
    rmSync(root, { recursive: true, force: true });
    mkdirSync(target, { recursive: true });
    copyDeclarations(path.join(extracted, "package"), target);
    if (!existsSync(path.join(target, "package.json"))) throw new Error("declarations copy lost package.json");
    writeFileSync(marker, JSON.stringify({ version, integrity: actual, declarationsOnly: true }, null, 2) + "\n");
  } finally {
    rmSync(work, { recursive: true, force: true });
  }
  return root;
}

if (import.meta.url === `file://${process.argv[1]}` || path.resolve(process.argv[1] ?? "") === import.meta.filename) {
  const root = ensureDeclarations();
  console.log(`openclaw declarations ready: ${path.relative(bridgeRoot, root)}`);
}
