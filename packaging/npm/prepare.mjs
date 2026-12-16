#!/usr/bin/env node
import fs from 'node:fs';
import path from 'node:path';
import { pathToFileURL } from 'node:url';
import {
  extractTargetDigests,
  parseArgs,
  validateRepo,
  writeFileAtomic,
} from '../homebrew/render.mjs';

const FORBIDDEN_SCRIPTS = new Set([
  'preinstall',
  'install',
  'postinstall',
  'prepare',
  'prepublish',
  'prepublishOnly',
]);

export function validatePackageManifest(pkg) {
  if (!pkg || typeof pkg !== 'object') throw new Error('package.json is not an object');
  if (pkg.name !== 'openwiz-cli') throw new Error(`unexpected package name: ${JSON.stringify(pkg.name)}`);
  for (const field of ['dependencies', 'optionalDependencies', 'peerDependencies']) {
    if (pkg[field] && Object.keys(pkg[field]).length > 0) {
      throw new Error(`package.json must not declare ${field}`);
    }
  }
  for (const script of Object.keys(pkg.scripts ?? {})) {
    if (FORBIDDEN_SCRIPTS.has(script)) {
      throw new Error(`package.json must not declare install lifecycle script ${script}`);
    }
  }
}

export function preparePackage({
  version,
  sha256sumsText,
  packageDir,
  repo = 'openwizdev/OpenWiz',
  assets = null,
  checkDir = null,
}) {
  const cleanRepo = validateRepo(repo);
  const { version: v, targets } = extractTargetDigests({ version, sha256sumsText, assets, checkDir });
  const pkgPath = path.join(packageDir, 'package.json');
  const pkg = JSON.parse(fs.readFileSync(pkgPath, 'utf8'));
  validatePackageManifest(pkg);

  const nextPkg = { ...pkg, version: v };
  const release = { version: v, tag: `v${v}`, repo: cleanRepo, targets };

  writeFileAtomic(path.join(packageDir, 'lib', 'release.json'), `${JSON.stringify(release, null, 2)}\n`);
  writeFileAtomic(pkgPath, `${JSON.stringify(nextPkg, null, 2)}\n`);
  return { version: v, release };
}

function cli(argv) {
  const opts = parseArgs(argv, {
    version: 'value',
    sha256sums: 'value',
    'assets-json': 'value',
    'check-dir': 'value',
    repo: 'value',
    'package-dir': 'value',
  });
  if (!opts.version || !opts.sha256sums || !opts['package-dir']) {
    throw new Error('required flags: --version <0.x.y> --sha256sums <file> --package-dir <dir>');
  }
  const sha256sumsText = fs.readFileSync(opts.sha256sums, 'utf8');
  const assets = opts['assets-json'] ? JSON.parse(fs.readFileSync(opts['assets-json'], 'utf8')) : null;
  preparePackage({
    version: opts.version,
    sha256sumsText,
    packageDir: opts['package-dir'],
    repo: opts.repo ?? 'openwizdev/OpenWiz',
    assets,
    checkDir: opts['check-dir'] ?? null,
  });
}

if (process.argv[1] && import.meta.url === pathToFileURL(path.resolve(process.argv[1])).href) {
  try {
    cli(process.argv.slice(2));
  } catch (err) {
    process.stderr.write(`npm-prepare: refused: ${err.message}\n`);
    process.exit(1);
  }
}
