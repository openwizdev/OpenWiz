import assert from "node:assert/strict";
import { execFileSync, spawnSync } from "node:child_process";
import { mkdirSync, mkdtempSync, readFileSync, rmSync, symlinkSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";

const revision = "0612c3ad53f953be8e61d38ff606544770991a18";
const [checkout, ...extraArgs] = process.argv.slice(2);
assert.ok(checkout && extraArgs.length === 0, "Pass the local marketplace checkout.");
const fixture = new URL("../../../tests/fixtures/plugin-distribution-pins/cases.json", import.meta.url);
const {
  syntheticVersion: version,
  syntheticTagPrefix: tagPrefix,
  syntheticAbbreviationLength: abbreviationLength,
  syntheticCommitLength: commitLength,
  syntheticTreeDigestLength: digestLength,
} = JSON.parse(readFileSync(fixture, "utf8"));
assert.match(version, /^\d+\.\d+\.\d+$/);
assert.equal(tagPrefix, "synthetic/");
assert.equal(abbreviationLength, 7);
assert.equal(commitLength, 40);
assert.equal(digestLength, 64);
const sampleHex = "0123456789abcdef".repeat(4);
const commit = sampleHex.slice(0, commitLength);
const cases = [
  { name: "version range", pin: { range: `^${version}`, tagPrefix }, accepted: true },
  { name: "tag ref", pin: { ref: `refs/tags/${tagPrefix}v${version}` }, accepted: true },
  { name: "abbreviated commit ref", pin: { ref: commit.slice(0, abbreviationLength) }, accepted: true },
  { name: "full commit ref", pin: { ref: commit }, accepted: true },
  {
    name: "full commit ref with tree digest",
    pin: { ref: commit, treeSha256: sampleHex.slice(0, digestLength) },
    accepted: false,
  },
];
const entryFile = "entries/synthetic-plugin.json";
const env = {
  PATH: process.env.PATH,
  GIT_ALLOW_PROTOCOL: "",
  GIT_NO_LAZY_FETCH: "1",
  GIT_CONFIG_NOSYSTEM: "1",
  GIT_CONFIG_GLOBAL: "/dev/null",
  GIT_AUTHOR_DATE: "2030-01-01T00:00:00Z",
  GIT_COMMITTER_DATE: "2030-01-01T00:00:00Z",
};

function git(cwd, ...args) {
  return execFileSync("git", args, { cwd, env, timeout: 30_000, encoding: "utf8" });
}

assert.equal(git(checkout, "rev-parse", "HEAD").trim(), revision, "Wrong marketplace revision.");
const scratch = mkdtempSync(join(tmpdir(), "plugin-pin-proof-"));

try {
  for (const path of [
    "schema/marketplace.schema.json",
    "schema/marketplace-v2.schema.json",
    "scripts/build.mjs",
    "scripts/marketplace-lib.mjs",
    "reserved-plugin-ids.json",
  ]) {
    const target = join(scratch, path);
    mkdirSync(dirname(target), { recursive: true });
    writeFileSync(target, git(checkout, "show", `${revision}:${path}`));
  }
  symlinkSync(resolve(checkout, "node_modules"), join(scratch, "node_modules"), "dir");
  writeFileSync(join(scratch, "marketplace.base.json"), JSON.stringify({
    schemaVersion: 1,
    name: "synthetic-marketplace",
    displayName: "Synthetic Marketplace",
  }));
  writeFileSync(join(scratch, "bb-official-screenshots.json"), "{}");
  mkdirSync(join(scratch, "entries"));
  writeFileSync(join(scratch, entryFile), "{}");
  git(scratch, "init", "--quiet");
  git(scratch, "add", entryFile);
  git(scratch, "-c", "user.name=Synthetic Builder", "-c", "user.email=builder@example.com",
    "commit", "--quiet", "-m", "Add synthetic plugin entry");

  for (const { name, pin, accepted } of cases) {
    const source = { git: { url: "https://example.invalid/synthetic/plugin.git", subdir: "plugin", ...pin } };
    writeFileSync(join(scratch, entryFile), JSON.stringify({
      id: "synthetic-plugin",
      displayName: "Synthetic Plugin",
      description: "An offline schema fixture.",
      icon: "Zap",
      author: { name: "Synthetic Publisher" },
      source,
    }));
    const run = spawnSync(process.execPath, ["scripts/build.mjs"], {
      cwd: scratch, env, timeout: 30_000, encoding: "utf8",
    });
    const passed = run.status === 0;
    if (passed) {
      for (const path of ["dist/marketplace.json", "dist/v2/marketplace.json"]) {
        const manifest = JSON.parse(readFileSync(join(scratch, path), "utf8"));
        assert.deepEqual(manifest.plugins.map((entry) => entry.source), [source], name);
      }
    } else {
      assert.equal(run.status, 1, `${name}: validator did not finish`);
      const diagnostics = run.stderr.split("\n");
      for (const location of [
        "synthetic-plugin.json: /source/git",
        "v1 schema: /plugins/0/source/git",
        "v2 schema: /plugins/0/source/git",
      ]) {
        assert.ok(diagnostics.includes(`error: ${location} must NOT have additional properties`),
          `${name}: missing schema refusal at ${location}`);
      }
    }
    const result = passed ? "accepted" : "refused by entry, v1 and v2 schemas";
    if (passed !== accepted) {
      console.error(`${name}: expected ${accepted ? "acceptance" : "refusal"}; ${result}`);
      process.exitCode = 1;
    } else {
      console.log(`${name}: ${result}`);
    }
  }
} finally {
  rmSync(scratch, { recursive: true, force: true });
}
