export class LauncherError extends Error {}
export function detectTarget() { throw new LauncherError('not implemented'); }
export function verifyDigest() { throw new LauncherError('not implemented'); }
export function parseTar() { throw new LauncherError('not implemented'); }
export function verifyMembers() { throw new LauncherError('not implemented'); }
export async function ensureInstalled() { throw new LauncherError('not implemented'); }
export async function main() { process.exit(1); }
