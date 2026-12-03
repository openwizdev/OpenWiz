class ReadError(Exception):
    pass


def git_output(command, **kwargs):
    raise NotImplementedError


def https_get(url):
    raise NotImplementedError


def evaluate(version, phase, evidence_root):
    return []
