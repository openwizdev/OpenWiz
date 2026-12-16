#!/usr/bin/env node
export const REQUIRED_TARGETS = [
  'aarch64-apple-darwin',
  'x86_64-apple-darwin',
  'aarch64-unknown-linux-gnu',
  'x86_64-unknown-linux-gnu',
];

export function parseSha256Sums() {
  throw new Error('not implemented');
}

export function renderFormula() {
  return '# stub\n';
}

if (import.meta.url === `file://${process.argv[1]}`) {
  process.stderr.write('not implemented\n');
  process.exit(1);
}
