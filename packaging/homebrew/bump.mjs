#!/usr/bin/env node
import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { pathToFileURL } from 'node:url';
import { parseArgs, renderFormula, validateVersion, writeFileAtomic } from './render.mjs';

const BRANCH_RE = /^(?!-)[A-Za-z0-9._/-]+$/;
const ENV_NAME_RE = /^[A-Z][A-Z0-9_]*$/;
const GIT_TIMEOUT_MS = 60_000;
const HTTP_TIMEOUT_MS = 30_000;

function validateBranch(branch) {
  if (typeof branch !== 'string' || !BRANCH_RE.test(branch) || branch.includes('..') || branch.endsWith('.lock')) {
    throw new Error(`invalid branch name: ${JSON.stringify(branch)}`);
  }
  return branch;
}

function git(args, { cwd, env } = {}) {
  return execFileSync('git', args, {
    cwd,
    env,
    encoding: 'utf8',
    timeout: GIT_TIMEOUT_MS,
    stdio: ['ignore', 'pipe', 'pipe'],
  });
}

function makeGitEnv(tmp, token) {
  const env = { ...process.env, GIT_TERMINAL_PROMPT: '0' };
  if (!token) return env;
  const askpass = path.join(tmp, 'askpass.sh');
  fs.writeFileSync(
    askpass,
    '#!/bin/sh\ncase "$1" in\n  *Username*) printf "%s\\n" "x-access-token" ;;\n  *) printf "%s\\n" "$OPENWIZ_TAP_ASKPASS_TOKEN" ;;\nesac\n',
    { mode: 0o700 },
  );
  env.GIT_ASKPASS = askpass;
  env.OPENWIZ_TAP_ASKPASS_TOKEN = token;
  return env;
}

export async function bumpTap({
  version,
  sha256sumsText,
  tapRepo,
  repo = 'openwizdev/OpenWiz',
  assets = null,
  checkDir = null,
  baseBranch = 'main',
  branch = null,
  push = false,
  prApi = null,
  token = null,
}) {
  const cleanVersion = validateVersion(version);
  if (!tapRepo) throw new Error('missing --tap-repo');
  const cleanBase = validateBranch(baseBranch);
  const cleanBranch = validateBranch(branch ?? `bump/openwiz-v${cleanVersion}`);
  const rendered = renderFormula({ version: cleanVersion, sha256sumsText, repo, assets, checkDir });

  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'openwiz-tap-bump-'));
  try {
    const work = path.join(tmp, 'tap');
    const env = makeGitEnv(tmp, token);
    git(['clone', '--branch', cleanBase, '--single-branch', '--', tapRepo, work], { env });
    git(['checkout', '-b', cleanBranch], { cwd: work, env });

    const formulaPath = path.join(work, 'Formula', 'openwiz.rb');
    const existing = fs.existsSync(formulaPath) ? fs.readFileSync(formulaPath, 'utf8') : null;
    if (existing === rendered) {
      return { status: 'unchanged', version: cleanVersion, branch: cleanBranch };
    }

    writeFileAtomic(formulaPath, rendered);
    git(['add', '--', 'Formula/openwiz.rb'], { cwd: work, env });
    git(
      ['commit', '-m', `Pin the OpenWiz formula to v${cleanVersion}`, '-m', `Rendered from ${repo} v${cleanVersion} SHA256SUMS.`],
      { cwd: work, env },
    );

    if (push) {
      git(['push', 'origin', '--', `HEAD:refs/heads/${cleanBranch}`], { cwd: work, env });
    }

    let pr = null;
    if (prApi) {
      const headers = { 'content-type': 'application/json', accept: 'application/vnd.github+json' };
      if (token) headers.authorization = `Bearer ${token}`;
      const res = await fetch(prApi, {
        method: 'POST',
        headers,
        signal: AbortSignal.timeout(HTTP_TIMEOUT_MS),
        body: JSON.stringify({
          title: `openwiz ${cleanVersion}`,
          head: cleanBranch,
          base: cleanBase,
          body: `Bump \`Formula/openwiz.rb\` to \`v${cleanVersion}\` from verified \`SHA256SUMS\`.`,
        }),
      });
      const text = await res.text();
      if (!res.ok) {
        throw new Error(`PR creation failed (HTTP ${res.status}): ${text.slice(0, 200)}`);
      }
      pr = JSON.parse(text);
    }

    return { status: 'updated', version: cleanVersion, branch: cleanBranch, pushed: push, pr };
  } finally {
    fs.rmSync(tmp, { recursive: true, force: true });
  }
}

async function cli(argv) {
  const opts = parseArgs(argv, {
    version: 'value',
    sha256sums: 'value',
    'assets-json': 'value',
    'check-dir': 'value',
    repo: 'value',
    'tap-repo': 'value',
    'base-branch': 'value',
    branch: 'value',
    push: 'bool',
    'pr-api': 'value',
    'token-env': 'value',
  });
  if (!opts.version || !opts.sha256sums || !opts['tap-repo']) {
    throw new Error('required flags: --version <0.x.y> --sha256sums <file> --tap-repo <url-or-path>');
  }
  let token = null;
  if (opts['token-env']) {
    if (!ENV_NAME_RE.test(opts['token-env'])) throw new Error(`invalid --token-env name: ${opts['token-env']}`);
    token = process.env[opts['token-env']] || null;
    if (!token) throw new Error(`environment variable ${opts['token-env']} is unset or empty`);
  }
  const sha256sumsText = fs.readFileSync(opts.sha256sums, 'utf8');
  const assets = opts['assets-json'] ? JSON.parse(fs.readFileSync(opts['assets-json'], 'utf8')) : null;
  const result = await bumpTap({
    version: opts.version,
    sha256sumsText,
    tapRepo: opts['tap-repo'],
    repo: opts.repo ?? 'openwizdev/OpenWiz',
    assets,
    checkDir: opts['check-dir'] ?? null,
    baseBranch: opts['base-branch'] ?? 'main',
    branch: opts.branch ?? null,
    push: Boolean(opts.push),
    prApi: opts['pr-api'] ?? null,
    token,
  });
  process.stdout.write(`${JSON.stringify(result)}\n`);
}

if (process.argv[1] && import.meta.url === pathToFileURL(path.resolve(process.argv[1])).href) {
  cli(process.argv.slice(2)).catch((err) => {
    process.stderr.write(`homebrew-bump: refused: ${err.message}\n`);
    process.exit(1);
  });
}
