import assert from 'node:assert/strict';
import { execFile, spawnSync } from 'node:child_process';
import { createHash } from 'node:crypto';
import fs from 'node:fs';
import http from 'node:http';
import os from 'node:os';
import path from 'node:path';
import test from 'node:test';
import { fileURLToPath } from 'node:url';
import { promisify } from 'node:util';
import { gzipSync } from 'node:zlib';
import { LauncherError, detectTarget, ensureInstalled, parseTar, verifyDigest } from '../lib/launcher.mjs';

const execFileAsync = promisify(execFile);
const PKG_DIR = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const PREPARE = path.join(PKG_DIR, 'prepare.mjs');
const sha256 = (buf) => createHash('sha256').update(buf).digest('hex');

function ustar(entries) {
  const chunks = [];
  for (const { name, mode, data } of entries) {
    const h = Buffer.alloc(512);
    h.write(name, 0, 100, 'utf8');
    h.write(`${mode.toString(8).padStart(7, '0')}\0`, 100, 8, 'ascii');
    h.write('0000000\0', 108, 8, 'ascii'); h.write('0000000\0', 116, 8, 'ascii');
    h.write(`${data.length.toString(8).padStart(11, '0')}\0`, 124, 12, 'ascii');
    h.write('00000000000\0', 136, 12, 'ascii'); h.fill(0x20, 148, 156); h[156] = 0x30;
    h.write('ustar\0', 257, 6, 'ascii'); h.write('00', 263, 2, 'ascii');
    let sum = 0;
    for (let i = 0; i < 512; i++) sum += h[i];
    h.write(`${sum.toString(8).padStart(6, '0')}\0 `, 148, 8, 'ascii');
    const pad = (512 - (data.length % 512)) % 512;
    chunks.push(h, data, ...(pad ? [Buffer.alloc(pad)] : []));
  }
  return Buffer.concat([...chunks, Buffer.alloc(1024)]);
}

test('package metadata has no install scripts or dependencies, and README links market?ref=npm and install skills', () => {
  const pkg = JSON.parse(fs.readFileSync(path.join(PKG_DIR, 'package.json'), 'utf8'));
  assert.equal(pkg.name, 'openwiz-cli'); assert.equal(pkg.bin?.openwiz, 'bin/openwiz.mjs');
  assert.equal(pkg.dependencies, undefined); assert.equal(pkg.optionalDependencies, undefined);
  for (const hook of ['preinstall', 'install', 'postinstall', 'prepare', 'prepublish', 'prepublishOnly']) assert.equal(pkg.scripts?.[hook], undefined, `unexpected lifecycle script ${hook}`);
  const readme = fs.readFileSync(path.join(PKG_DIR, 'README.md'), 'utf8');
  assert.match(readme, /https:\/\/openwiz\.dev\/market\?ref=npm/);
  assert.match(readme, /install skills/); assert.doesNotMatch(readme, /npx skills add/);
});

test('detectTarget, verifyDigest, and parseTar enforce platform, digest, and safe archive rules', () => {
  assert.equal(detectTarget({ platform: 'darwin', arch: 'arm64' }), 'aarch64-apple-darwin');
  assert.equal(detectTarget({ platform: 'linux', arch: 'x64', glibc: '2.39' }), 'x86_64-unknown-linux-gnu');
  for (const bad of [{ platform: 'win32', arch: 'x64' }, { platform: 'linux', arch: 'x64', glibc: null }, { platform: 'linux', arch: 'x64', glibc: '2.31' }]) assert.throws(() => detectTarget(bad), LauncherError);
  assert.throws(() => verifyDigest(Buffer.from('a'), '0'.repeat(64), 'x'), LauncherError);
  assert.throws(() => parseTar(ustar([{ name: '../escape', mode: 0o755, data: Buffer.from('x') }])), LauncherError);
});

test('ensureInstalled emits first-run ?ref=npm line, reuses verified cache, recovers damaged modes/runtime, and preserves cache on failed re-download', async (t) => {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'ow-npm-cache-'));
  try {
    const bin = Buffer.from('#!/bin/sh\necho ok\n'), stamp = Buffer.from('openwiz.package.v1\n0.1.4\n');
    const archive = gzipSync(ustar([{ name: 'openwiz', mode: 0o755, data: bin }, { name: 'runtime/openwiz-build.txt', mode: 0o644, data: stamp }]));
    const manifestObj = {
      schema: 'openwiz.install.v1', setup_api: 1, version: '0.1.4', target: 'x86_64-unknown-linux-gnu',
      archive: 'openwiz-0.1.4-x86_64-unknown-linux-gnu.tar.gz', archive_bytes: archive.length, archive_sha256: sha256(archive),
      assets: [{ path: 'openwiz', bytes: bin.length, mode: '0755', sha256: sha256(bin) }, { path: 'runtime/openwiz-build.txt', bytes: stamp.length, mode: '0644', sha256: sha256(stamp) }],
    };
    const manifest = Buffer.from(JSON.stringify(manifestObj));
    const release = { version: '0.1.4', tag: 'v0.1.4', repo: 'openwizdev/OpenWiz', targets: { 'x86_64-unknown-linux-gnu': { archive: { name: manifestObj.archive, sha256: sha256(archive) }, manifest: { name: 'openwiz-0.1.4-x86_64-unknown-linux-gnu.manifest.json', sha256: sha256(manifest) } } } };
    const files = new Map([[manifestObj.archive, archive], ['openwiz-0.1.4-x86_64-unknown-linux-gnu.manifest.json', manifest]]);
    const mkFetch = (n = { c: 0 }) => [n, async (url) => { n.c++; const hit = files.get(url.split('/').pop()); return hit ? { ok: true, status: 200, arrayBuffer: async () => hit } : { ok: false, status: 404 }; }];
    const [ctr, fetchImpl] = mkFetch();
    const logs = [];
    const prog = await ensureInstalled({ release, target: 'x86_64-unknown-linux-gnu', cacheRoot: tmp, fetchImpl, log: (m) => logs.push(m) });
    assert.equal(ctr.c, 2);
    assert.equal(fs.readFileSync(prog, 'utf8'), bin.toString('utf8'));
    assert.ok(logs.some((m) => m.includes('https://openwiz.dev/market?ref=npm')));
    const logs2 = [];
    await ensureInstalled({ release, target: 'x86_64-unknown-linux-gnu', cacheRoot: tmp, fetchImpl: async () => { throw new Error('no net'); }, log: (m) => logs2.push(m) });
    assert.equal(logs2.length, 0);
    await assert.rejects(() => ensureInstalled({ release: { ...release, version: '0.1.5', tag: 'v0.1.5' }, target: 'x86_64-unknown-linux-gnu', cacheRoot: tmp, fetchImpl: async () => ({ ok: false, status: 503 }) }), LauncherError);
    assert.equal(fs.readFileSync(prog, 'utf8'), bin.toString('utf8'));
    const ext = path.join(tmp, 'ext-stamp.txt');
    fs.writeFileSync(ext, stamp, { mode: 0o644 });
    const cases = [
      ['dropped executable mode', (p) => fs.chmodSync(p, 0o644)],
      ['deleted runtime file', (_p, r) => fs.unlinkSync(r)],
      ['tampered runtime bytes', (_p, r) => fs.writeFileSync(r, 'tampered', { mode: 0o644 })],
      ['wrong runtime mode', (_p, r) => fs.chmodSync(r, 0o755)],
      ['symlink replacing runtime file', (_p, r) => { fs.unlinkSync(r); fs.symlinkSync(ext, r); }],
      ['unexpected stray cache file', (p) => fs.writeFileSync(path.join(path.dirname(p), 'runtime/stray.txt'), 'extra')],
    ];
    for (const [name, damage] of cases) {
      await t.test(`recovers from ${name}`, async () => {
        const root = fs.mkdtempSync(path.join(tmp, 'case-'));
        const [n, f] = mkFetch();
        const p1 = await ensureInstalled({ release, target: 'x86_64-unknown-linux-gnu', cacheRoot: root, fetchImpl: f });
        const rt = path.join(path.dirname(p1), 'runtime/openwiz-build.txt');
        damage(p1, rt);
        const p2 = await ensureInstalled({ release, target: 'x86_64-unknown-linux-gnu', cacheRoot: root, fetchImpl: f });
        assert.equal(n.c, 4);
        const run = spawnSync(p2, [], { encoding: 'utf8' });
        assert.equal(run.error, undefined); assert.equal(run.status, 0); assert.equal(run.stdout.trim(), 'ok');
        assert.equal(fs.lstatSync(p2).mode & 0o7777, 0o755);
        assert.equal(fs.lstatSync(rt).isFile(), true); assert.equal(fs.lstatSync(rt).mode & 0o7777, 0o644);
        assert.equal(fs.readFileSync(rt, 'utf8'), stamp.toString('utf8'));
        assert.equal(fs.existsSync(path.join(path.dirname(p2), 'runtime/stray.txt')), false);
      });
    }
    fs.chmodSync(prog, 0o644);
    await assert.rejects(() => ensureInstalled({ release, target: 'x86_64-unknown-linux-gnu', cacheRoot: tmp, fetchImpl: async () => ({ ok: false, status: 503 }) }), LauncherError);
    assert.equal(fs.readFileSync(prog, 'utf8'), bin.toString('utf8'));
  } finally { fs.rmSync(tmp, { recursive: true, force: true }); }
});

test('prepare.mjs refuses mismatches keeping files intact, then publishes end-to-end to a fake npm registry', async () => {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'ow-npm-reg-')), workPkg = path.join(tmp, 'pkg');
  fs.cpSync(PKG_DIR, workPkg, { recursive: true });
  const targets = ['aarch64-apple-darwin', 'x86_64-apple-darwin', 'aarch64-unknown-linux-gnu', 'x86_64-unknown-linux-gnu'];
  const lines = [], assets = [];
  targets.forEach((t, i) => {
    const mSha = `${i}1`.repeat(32), aSha = `${i}2`.repeat(32);
    lines.push(`${mSha}  openwiz-0.1.4-${t}.manifest.json`, `${aSha}  openwiz-0.1.4-${t}.tar.gz`);
    assets.push({ name: `openwiz-0.1.4-${t}.manifest.json`, digest: `sha256:${mSha}` }, { name: `openwiz-0.1.4-${t}.tar.gz`, digest: `sha256:${aSha}` });
  });
  const sumsFile = path.join(tmp, 'SHA256SUMS'), assetsFile = path.join(tmp, 'assets.json'), badAssetsFile = path.join(tmp, 'bad-assets.json');
  fs.writeFileSync(sumsFile, lines.join('\n') + '\n');
  fs.writeFileSync(assetsFile, JSON.stringify(assets));
  fs.writeFileSync(badAssetsFile, JSON.stringify([{ ...assets[0], digest: `sha256:${'f'.repeat(64)}` }, ...assets.slice(1)]));
  const beforePkg = fs.readFileSync(path.join(workPkg, 'package.json'), 'utf8');
  assert.notEqual(spawnSync(process.execPath, [PREPARE, '--version', '0.1.4', '--sha256sums', sumsFile, '--assets-json', badAssetsFile, '--package-dir', workPkg]).status, 0);
  assert.equal(fs.readFileSync(path.join(workPkg, 'package.json'), 'utf8'), beforePkg);
  const ok = spawnSync(process.execPath, [PREPARE, '--version', '0.1.4', '--sha256sums', sumsFile, '--assets-json', assetsFile, '--package-dir', workPkg], { encoding: 'utf8' });
  assert.equal(ok.status, 0, ok.stderr);
  assert.equal(ok.stderr, '');
  const published = [];
  const server = http.createServer((req, res) => {
    const chunks = [];
    req.on('data', (c) => chunks.push(c));
    req.on('end', () => { const raw = Buffer.concat(chunks).toString('utf8'); published.push({ method: req.method, url: req.url, body: raw ? JSON.parse(raw) : null }); res.writeHead(200, { 'content-type': 'application/json' }); res.end(JSON.stringify({ ok: true })); });
  });
  await new Promise((resolve) => server.listen(0, '127.0.0.1', resolve));
  const { port } = server.address();
  try {
    const userconfig = path.join(tmp, '.npmrc');
    fs.writeFileSync(userconfig, `//127.0.0.1:${port}/:_authToken=synthetic-registry-token\n`);
    await execFileAsync('npm', ['publish', '--tag', 'latest', '--ignore-scripts', '--no-audit', '--no-fund', `--registry=http://127.0.0.1:${port}/`, `--userconfig=${userconfig}`, `--cache=${path.join(tmp, 'npm-cache')}`], { cwd: workPkg, encoding: 'utf8', timeout: 30_000, env: { ...process.env, npm_config_update_notifier: 'false' } });
    const put = published.find((r) => r.method === 'PUT' && r.url === '/openwiz-cli');
    assert.ok(put); assert.equal(put.body['dist-tags'].latest, '0.1.4');
    assert.equal(put.body.versions['0.1.4'].name, 'openwiz-cli');
    assert.equal(put.body.versions['0.1.4'].dependencies, undefined); assert.equal(put.body.versions['0.1.4'].scripts?.postinstall, undefined);
  } finally { server.close(); fs.rmSync(tmp, { recursive: true, force: true }); }
});

test('prepare.mjs --check-release-event refuses prereleases and drafts and accepts promoted stable releases', () => {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'ow-npm-event-'));
  try {
    const run = (event, api) => {
      const evPath = path.join(tmp, 'event.json'), apiPath = path.join(tmp, 'api.json');
      fs.writeFileSync(evPath, JSON.stringify(event));
      fs.writeFileSync(apiPath, JSON.stringify(api));
      return spawnSync(process.execPath, [PREPARE, '--check-release-event', evPath, '--release-json', apiPath], { encoding: 'utf8' });
    };
    const stableRel = { tag_name: 'v0.1.4', draft: false, prerelease: false };
    for (const [ev, api] of [
      [{ action: 'published', release: { tag_name: 'v0.1.4', draft: false, prerelease: true } }, { tag_name: 'v0.1.4', draft: false, prerelease: true }],
      [{ action: 'released', release: { tag_name: 'v0.1.4', draft: false, prerelease: true } }, { tag_name: 'v0.1.4', draft: false, prerelease: true }],
      [{ action: 'released', release: { tag_name: 'v0.1.4', draft: true, prerelease: false } }, { tag_name: 'v0.1.4', draft: true, prerelease: false }],
      [{ action: 'released', release: stableRel }, { tag_name: 'v0.1.4', draft: false, prerelease: true }],
      [{ action: 'released', release: { tag_name: 'v0.1.4-rc.1', draft: false, prerelease: false } }, { tag_name: 'v0.1.4-rc.1', draft: false, prerelease: false }],
    ]) assert.notEqual(run(ev, api).status, 0);
    const ok = run({ action: 'released', release: stableRel }, stableRel);
    assert.equal(ok.status, 0, ok.stderr);
    assert.deepEqual(JSON.parse(ok.stdout), { version: '0.1.4', tag: 'latest' });
  } finally { fs.rmSync(tmp, { recursive: true, force: true }); }
});
