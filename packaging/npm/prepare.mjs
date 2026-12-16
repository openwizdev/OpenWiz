#!/usr/bin/env node
export function preparePackage() { throw new Error('not implemented'); }
if (import.meta.url === `file://${process.argv[1]}`) {
  process.stderr.write('not implemented\n');
  process.exit(1);
}
