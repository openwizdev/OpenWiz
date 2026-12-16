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

function remoteBranchExists(work, env, cleanBranch) {
  const fullRef = `refs/heads/${cleanBranch}`;
  const out = git(['ls-remote', '--heads', 'origin', '--', fullRef], { cwd: work, env }).trim();
  if (!out) return false;
  return out.split('\n').some((line) => line.split('\t')[1] === fullRef);
}

function verifyReusableRemoteBranch(work, env, cleanBranch, rendered) {
  git(['fetch', 'origin', '--', `refs/heads/${cleanBranch}`], { cwd: work, env });
  let mergeBase;
  try {
    mergeBase = git(['merge-base', 'HEAD', 'FETCH_HEAD'], { cwd: work, env }).trim();
  } catch {
    throw new Error(`conflict: existing branch ${cleanBranch} has unrelated history`);
  }
  const changed = git(['diff', '--name-only', `${mergeBase}..FETCH_HEAD`], { cwd: work, env })
    .trim()
    .split('\n')
    .filter(Boolean);
  if (changed.length !== 1 || changed[0] !== 'Formula/openwiz.rb') {
    throw new Error(
      `conflict: existing branch ${cleanBranch} modifies unexpected files (${changed.join(', ') || 'none'})`,
    );
  }
  let remoteFormula;
  try {
    remoteFormula = git(['show', 'FETCH_HEAD:Formula/openwiz.rb'], { cwd: work, env });
  } catch {
    throw new Error(`conflict: existing branch ${cleanBranch} is missing Formula/openwiz.rb`);
  }
  if (remoteFormula !== rendered) {
    throw new Error(`conflict: existing branch ${cleanBranch} has different Formula/openwiz.rb content`);
  }
}

function parseRepoOwner(prApi) {
  const m = /^\/repos\/([^/]+)\/[^/]+\/pulls\/?$/.exec(new URL(prApi).pathname);
  return m ? m[1] : null;
}

function buildOpenPrQueryUrl(prApi, cleanBranch, cleanBase, owner) {
  const u = new URL(prApi);
  u.searchParams.set('state', 'open');
  u.searchParams.set('base', cleanBase);
  u.searchParams.set('per_page', '100');
  if (owner) u.searchParams.set('head', `${owner}:${cleanBranch}`);
  return u.toString();
}

async function findOpenPr(prApi, cleanBranch, cleanBase, headers) {
  const owner = parseRepoOwner(prApi);
  const res = await fetch(buildOpenPrQueryUrl(prApi, cleanBranch, cleanBase, owner), {
    method: 'GET',
    headers,
    signal: AbortSignal.timeout(HTTP_TIMEOUT_MS),
  });
  const text = await res.text();
  if (!res.ok) {
    throw new Error(`PR lookup failed (HTTP ${res.status}): ${text.slice(0, 200)}`);
  }
  const list = JSON.parse(text);
  if (!Array.isArray(list)) {
    throw new Error('PR lookup returned a non-array payload');
  }
  return (
    list.find(
      (p) =>
        p &&
        p.state === 'open' &&
        p.head?.ref === cleanBranch &&
        p.base?.ref === cleanBase &&
        (!owner || !p.head?.label || p.head.label === `${owner}:${cleanBranch}`),
    ) ?? null
  );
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
  if (cleanBranch === cleanBase) throw new Error('bump branch must differ from base branch');
  const rendered = renderFormula({ version: cleanVersion, sha256sumsText, repo, assets, checkDir });

  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'openwiz-tap-bump-'));
  try {
    const work = path.join(tmp, 'tap');
    const env = makeGitEnv(tmp, token);
    git(['clone', '--branch', cleanBase, '--single-branch', '--', tapRepo, work], { env });

    const formulaPath = path.join(work, 'Formula', 'openwiz.rb');
    const existing = fs.existsSync(formulaPath) ? fs.readFileSync(formulaPath, 'utf8') : null;
    if (existing === rendered) {
      return {
        status: 'unchanged',
        version: cleanVersion,
        branch: cleanBranch,
        pushed: false,
        reusedBranch: false,
        reusedPr: false,
        pr: null,
      };
    }

    let reusedBranch = false;
    let pushed = false;
    if (remoteBranchExists(work, env, cleanBranch)) {
      verifyReusableRemoteBranch(work, env, cleanBranch, rendered);
      reusedBranch = true;
    } else {
      git(['checkout', '-b', cleanBranch], { cwd: work, env });
      writeFileAtomic(formulaPath, rendered);
      git(['add', '--', 'Formula/openwiz.rb'], { cwd: work, env });
      git(
        ['commit', '-m', `Pin the OpenWiz formula to v${cleanVersion}`, '-m', `Rendered from ${repo} v${cleanVersion} SHA256SUMS.`],
        { cwd: work, env },
      );
      if (push) {
        git(['push', 'origin', '--', `HEAD:refs/heads/${cleanBranch}`], { cwd: work, env });
        pushed = true;
      }
    }

    let pr = null;
    let reusedPr = false;
    if (prApi) {
      const headers = { 'content-type': 'application/json', accept: 'application/vnd.github+json' };
      if (token) headers.authorization = `Bearer ${token}`;
      const existingPr = await findOpenPr(prApi, cleanBranch, cleanBase, headers);
      if (existingPr) {
        pr = existingPr;
        reusedPr = true;
      } else {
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
        if (res.ok) {
          pr = JSON.parse(text);
        } else if (res.status === 422) {
          const racedPr = await findOpenPr(prApi, cleanBranch, cleanBase, headers);
          if (!racedPr) {
            throw new Error(`PR creation failed (HTTP ${res.status}): ${text.slice(0, 200)}`);
          }
          pr = racedPr;
          reusedPr = true;
        } else {
          throw new Error(`PR creation failed (HTTP ${res.status}): ${text.slice(0, 200)}`);
        }
      }
    }

    return { status: 'updated', version: cleanVersion, branch: cleanBranch, pushed, reusedBranch, reusedPr, pr };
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
