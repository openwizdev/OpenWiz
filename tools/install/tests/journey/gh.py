#!/usr/bin/env python3
import functools
import importlib.util
import json
import os
import re
import sys

INIT_GH = os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(__file__))), 'init', 'fake_gh.py')


@functools.lru_cache(None)
def init_gh():
    spec = importlib.util.spec_from_file_location('init_gh', INIT_GH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def main(argv):
    if len(argv) == 2 and argv[0] == 'api' and re.fullmatch(r'repos/[^/]+/[^/]+/issues/[0-9]+', argv[1]):
        with open(os.environ['FAKE_GH_WORLD'], encoding='utf-8') as f:
            world = json.load(f)
        owner, name, _, number = argv[1].split('/')[1:]
        found = world.get('issues', {}).get('%s/%s#%s' % (owner, name, number))
        if found is None:
            sys.stderr.write('synthetic: HTTP 404\n')
            return 1
        print(json.dumps(found))
        return 0
    mod = init_gh()
    mod.WORLD = os.environ['FAKE_GH_WORLD']
    mod.INCLUDE = True
    return mod.main(argv)


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
