import { createHash, randomBytes } from 'node:crypto';
import { gunzipSync } from 'node:zlib';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { spawn } from 'node:child_process';

export class LauncherError extends Error {}

const TARGETS = {
  'darwin:arm64': 'aarch64-apple-darwin',
  'darwin:x64': 'x86_64-apple-darwin',
  'linux:x64': 'x86_64-unknown-linux-gnu',
  'linux:arm64': 'aarch64-unknown-linux-gnu',
};
export const MIN_GLIBC = [2, 34];
const MARKER = '.openwiz-npx.json';
const MANIFEST_COPY = '.openwiz-npx-manifest.json';
export const FIRST_RUN_MARKET_URL = 'https://openwiz.dev/market?ref=npm';

export function loadRelease(file = new URL('./release.json', import.meta.url)) {
  return JSON.parse(fs.readFileSync(file, 'utf8'));
}

export function glibcVersion() {
  if (process.platform !== 'linux') return null;
  try {
    return process.report?.getReport()?.header?.glibcVersionRuntime ?? null;
  } catch {
    return null;
  }
}

export function detectTarget({ platform = process.platform, arch = process.arch, glibc } = {}) {
  const target = TARGETS[`${platform}:${arch}`];
  if (!target) {
    throw new LauncherError(
      `OpenWiz has no prebuilt release for ${platform}/${arch}. ` +
        'Supported: macOS (Apple silicon or Intel) and Linux on x64 or arm64 with glibc 2.34 or later.',
    );
  }
  if (platform === 'linux') {
    const found = glibc === undefined ? glibcVersion() : glibc;
    const m = /^(\d+)\.(\d+)/.exec(found ?? '');
    if (!m) {
      throw new LauncherError(
        'OpenWiz on Linux needs glibc 2.34 or later; no glibc was found (musl/Alpine is not supported).',
      );
    }
    const [maj, min] = [Number(m[1]), Number(m[2])];
    if (maj < MIN_GLIBC[0] || (maj === MIN_GLIBC[0] && min < MIN_GLIBC[1])) {
      throw new LauncherError(`OpenWiz on Linux needs glibc 2.34 or later; this system has glibc ${found}.`);
    }
  }
  return target;
}

export function sha256(buf) {
  return createHash('sha256').update(buf).digest('hex');
}

export function verifyDigest(buf, expected, label, bytes) {
  if (!/^[0-9a-f]{64}$/.test(expected ?? '')) throw new LauncherError(`${label}: no pinned SHA-256 to check against`);
  if (bytes !== undefined && buf.length !== bytes) {
    throw new LauncherError(`${label}: expected ${bytes} bytes, got ${buf.length}; refusing to continue`);
  }
  const got = sha256(buf);
  if (got !== expected) {
    throw new LauncherError(`${label}: SHA-256 mismatch (expected ${expected}, got ${got}); refusing to continue`);
  }
  return got;
}

function octal(field) {
  const s = field.toString('latin1').replace(/[\0 ]+$/g, '').replace(/^[\0 ]+/, '');
  if (!/^[0-7]*$/.test(s)) throw new LauncherError('archive: malformed numeric header field');
  return s ? parseInt(s, 8) : 0;
}

function safePath(p) {
  if (!p || p.startsWith('/') || p.includes('\\') || p.includes('\0')) return false;
  return p.split('/').every((seg) => seg !== '' && seg !== '.' && seg !== '..');
}

export function parseTar(buf) {
  const members = [];
  const seen = new Set();
  let off = 0;
  while (off + 512 <= buf.length) {
    const h = buf.subarray(off, off + 512);
    if (h.every((b) => b === 0)) return members;
    const stored = octal(h.subarray(148, 156));
    let sum = 0;
    for (let i = 0; i < 512; i++) sum += i >= 148 && i < 156 ? 32 : h[i];
    if (sum !== stored) throw new LauncherError('archive: header checksum mismatch');
    const type = String.fromCharCode(h[156]);
    if (type !== '0' && type !== '\0') throw new LauncherError(`archive: member type '${type}' is not a regular file`);
    const name = h.subarray(0, 100).toString('utf8').replace(/\0.*$/s, '');
    const prefix = h.subarray(345, 500).toString('utf8').replace(/\0.*$/s, '');
    const p = prefix ? `${prefix}/${name}` : name;
    if (!safePath(p)) throw new LauncherError(`archive: unsafe member path ${JSON.stringify(p)}`);
    if (seen.has(p)) throw new LauncherError(`archive: duplicate member ${p}`);
    seen.add(p);
    const mode = octal(h.subarray(100, 108)) & 0o7777;
    const size = octal(h.subarray(124, 136));
    const start = off + 512;
    if (start + size > buf.length) throw new LauncherError(`archive: member ${p} is truncated`);
    members.push({ path: p, mode, data: buf.subarray(start, start + size) });
    off = start + Math.ceil(size / 512) * 512;
  }
  throw new LauncherError('archive: missing end-of-archive marker');
}

function parseMode(raw, label) {
  if (typeof raw !== 'string' || !/^[0-7]{3,4}$/.test(raw)) {
    throw new LauncherError(`${label}: invalid octal mode ${JSON.stringify(raw)}`);
  }
  return parseInt(raw, 8) & 0o7777;
}

function validateManifestAssets(manifest, { version, target }) {
  if (!manifest || typeof manifest !== 'object') {
    throw new LauncherError('manifest: not an object');
  }
  if (manifest.schema !== 'openwiz.install.v1' || manifest.setup_api !== 1) {
    throw new LauncherError('manifest: not an openwiz.install.v1 manifest with setup API 1');
  }
  if (manifest.version !== version || manifest.target !== target) {
    throw new LauncherError(`manifest: describes ${manifest.version}/${manifest.target}, expected ${version}/${target}`);
  }
  if (!Array.isArray(manifest.assets)) throw new LauncherError('manifest: assets must be an array');
  const assets = new Map();
  for (const a of manifest.assets) {
    if (!a || typeof a !== 'object') throw new LauncherError('manifest: malformed asset entry');
    if (assets.has(a.path)) throw new LauncherError(`manifest: duplicate asset ${a.path}`);
    if (!(a.path === 'openwiz' || (typeof a.path === 'string' && a.path.startsWith('runtime/'))) || !safePath(a.path)) {
      throw new LauncherError(`manifest: asset ${a.path} is outside openwiz and runtime/`);
    }
    if (!Number.isInteger(a.bytes) || a.bytes < 0) {
      throw new LauncherError(`manifest: invalid byte count for ${a.path}`);
    }
    assets.set(a.path, { ...a, parsedMode: parseMode(a.mode, `manifest: ${a.path}`) });
  }
  if (!assets.has('openwiz')) throw new LauncherError('manifest: no openwiz program');
  return assets;
}

export function verifyMembers(members, manifest, { version, target }) {
  const assets = validateManifestAssets(manifest, { version, target });
  for (const m of members) {
    const a = assets.get(m.path);
    if (!a) throw new LauncherError(`archive: member ${m.path} is not listed in the manifest`);
    if (m.data.length !== a.bytes) throw new LauncherError(`archive: ${m.path} size differs from the manifest`);
    if (m.mode !== a.parsedMode) throw new LauncherError(`archive: ${m.path} mode differs from the manifest`);
    verifyDigest(m.data, a.sha256, `archive: ${m.path}`);
  }
  if (members.length !== assets.size) throw new LauncherError('archive: manifest lists files the archive lacks');
  return true;
}

export function defaultCacheRoot(env = process.env, platform = process.platform, home = os.homedir()) {
  if (env.OPENWIZ_NPX_CACHE) return path.resolve(env.OPENWIZ_NPX_CACHE);
  if (platform === 'darwin') return path.join(home, 'Library', 'Caches', 'openwiz-npx');
  const xdg = env.XDG_CACHE_HOME && path.isAbsolute(env.XDG_CACHE_HOME) ? env.XDG_CACHE_HOME : path.join(home, '.cache');
  return path.join(xdg, 'openwiz-npx');
}

export function releaseUrl(release, name) {
  return `https://github.com/${release.repo}/releases/download/${release.tag}/${name}`;
}

async function download(url, fetchImpl) {
  const res = await fetchImpl(url, { redirect: 'follow', signal: AbortSignal.timeout(180_000) });
  if (!res.ok) throw new LauncherError(`download failed (${res.status}) for ${url}`);
  return Buffer.from(await res.arrayBuffer());
}

function verifyCachedTree(dir, assets) {
  const allowedDirs = new Set();
  for (const rel of assets.keys()) {
    const parts = rel.split('/');
    for (let i = 1; i < parts.length; i++) allowedDirs.add(parts.slice(0, i).join('/'));
  }
  const seen = new Set();
  const walk = (absDir, relPrefix) => {
    for (const entry of fs.readdirSync(absDir)) {
      if (!relPrefix && (entry === MARKER || entry === MANIFEST_COPY)) continue;
      const rel = relPrefix ? `${relPrefix}/${entry}` : entry;
      const full = path.join(absDir, entry);
      const st = fs.lstatSync(full);
      if (st.isSymbolicLink()) return false;
      if (st.isDirectory()) {
        if (!allowedDirs.has(rel)) return false;
        if (!walk(full, rel)) return false;
      } else if (st.isFile()) {
        const asset = assets.get(rel);
        if (!asset) return false;
        if (st.size !== asset.bytes) return false;
        if ((st.mode & 0o7777) !== asset.parsedMode) return false;
        verifyDigest(fs.readFileSync(full), asset.sha256, `cached ${rel}`, asset.bytes);
        seen.add(rel);
      } else {
        return false;
      }
    }
    return true;
  };
  return walk(dir, '') && seen.size === assets.size;
}

function readMarker(dir, release, target) {
  try {
    if (!fs.lstatSync(dir).isDirectory()) return null;
    const markerPath = path.join(dir, MARKER);
    const manifestPath = path.join(dir, MANIFEST_COPY);
    if (!fs.lstatSync(markerPath).isFile() || !fs.lstatSync(manifestPath).isFile()) return null;
    const marker = JSON.parse(fs.readFileSync(markerPath, 'utf8'));
    const pin = release.targets[target];
    if (
      marker.version !== release.version ||
      marker.target !== target ||
      marker.archive_sha256 !== pin.archive.sha256 ||
      marker.manifest_sha256 !== pin.manifest.sha256
    ) {
      return null;
    }
    const manifestBuf = fs.readFileSync(manifestPath);
    verifyDigest(manifestBuf, pin.manifest.sha256, 'cached manifest');
    const manifest = JSON.parse(manifestBuf.toString('utf8'));
    if (manifest.archive !== pin.archive.name || manifest.archive_sha256 !== pin.archive.sha256) return null;
    const assets = validateManifestAssets(manifest, { version: release.version, target });
    if (!verifyCachedTree(dir, assets)) return null;
    return path.join(dir, 'openwiz');
  } catch {
    return null;
  }
}

export async function ensureInstalled({ release, target, cacheRoot, fetchImpl = globalThis.fetch, log = () => {} }) {
  const pin = release.targets[target];
  if (!pin) throw new LauncherError(`release ${release.version} has no pinned assets for ${target}`);
  fs.mkdirSync(cacheRoot, { recursive: true, mode: 0o700 });
  const root = fs.realpathSync(cacheRoot);
  const dir = path.join(root, release.version, target);
  const cached = readMarker(dir, release, target);
  if (cached) return cached;

  log(`openwiz: fetching OpenWiz ${release.version} (${target}) from github.com/${release.repo} releases`);
  const manifestBuf = await download(releaseUrl(release, pin.manifest.name), fetchImpl);
  verifyDigest(manifestBuf, pin.manifest.sha256, pin.manifest.name);
  const manifest = JSON.parse(manifestBuf.toString('utf8'));
  if (manifest.archive !== pin.archive.name || manifest.archive_sha256 !== pin.archive.sha256) {
    throw new LauncherError('manifest: archive name or hash differs from the pinned release');
  }
  const archive = await download(releaseUrl(release, pin.archive.name), fetchImpl);
  verifyDigest(archive, pin.archive.sha256, pin.archive.name, manifest.archive_bytes);
  const members = parseTar(gunzipSync(archive));
  verifyMembers(members, manifest, { version: release.version, target });

  fs.mkdirSync(path.dirname(dir), { recursive: true, mode: 0o700 });
  const staging = `${dir}.staging-${process.pid}-${randomBytes(4).toString('hex')}`;
  let backup = null;
  try {
    fs.mkdirSync(staging, { mode: 0o700 });
    for (const m of members) {
      const dest = path.join(staging, m.path);
      fs.mkdirSync(path.dirname(dest), { recursive: true, mode: 0o700 });
      fs.writeFileSync(dest, m.data, { mode: m.mode, flag: 'wx' });
      fs.chmodSync(dest, m.mode);
    }
    fs.writeFileSync(path.join(staging, MANIFEST_COPY), manifestBuf, { mode: 0o600 });
    fs.writeFileSync(
      path.join(staging, MARKER),
      JSON.stringify({
        version: release.version,
        target,
        archive_sha256: pin.archive.sha256,
        manifest_sha256: pin.manifest.sha256,
      }),
      { mode: 0o600 },
    );
    let hasExisting = false;
    try {
      fs.lstatSync(dir);
      hasExisting = true;
    } catch {}
    if (hasExisting) {
      backup = `${dir}.old-${process.pid}-${randomBytes(4).toString('hex')}`;
      fs.renameSync(dir, backup);
    }
    fs.renameSync(staging, dir);
    if (backup) {
      try {
        fs.rmSync(backup, { recursive: true, force: true });
      } catch {}
    }
  } catch (err) {
    fs.rmSync(staging, { recursive: true, force: true });
    if (backup) {
      let restored = false;
      if (!fs.existsSync(dir)) {
        try {
          fs.renameSync(backup, dir);
          restored = true;
        } catch {}
      }
      if (!restored) {
        try {
          fs.rmSync(backup, { recursive: true, force: true });
        } catch {}
      }
    }
    const raced = readMarker(dir, release, target);
    if (raced) return raced;
    throw err;
  }
  log(`openwiz: verified SHA-256 of the archive and all ${members.length} files`);
  log(`openwiz: browse verified drivers, harnesses and skills at ${FIRST_RUN_MARKET_URL}`);
  return path.join(dir, 'openwiz');
}

export async function main(argv = process.argv.slice(2)) {
  try {
    const release = loadRelease();
    const target = detectTarget();
    const program = await ensureInstalled({
      release,
      target,
      cacheRoot: defaultCacheRoot(),
      log: (msg) => process.stderr.write(`${msg}\n`),
    });
    const child = spawn(program, argv, { stdio: 'inherit' });
    for (const sig of ['SIGINT', 'SIGTERM', 'SIGHUP']) process.on(sig, () => child.kill(sig));
    child.on('error', (err) => {
      process.stderr.write(`openwiz: could not start ${program}: ${err.message}\n`);
      process.exit(1);
    });
    child.on('exit', (code, signal) => {
      if (signal) {
        process.removeAllListeners(signal);
        process.kill(process.pid, signal);
      } else {
        process.exit(code ?? 1);
      }
    });
  } catch (err) {
    process.stderr.write(`openwiz: ${err instanceof LauncherError ? err.message : err.stack}\n`);
    process.exit(1);
  }
}
