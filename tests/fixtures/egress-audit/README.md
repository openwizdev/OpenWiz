# Synthetic egress audit cases

The baseline source tree is `sources/`. Read the samples as UTF-8 text. The snippets define functions with no entry point, and every endpoint is under the reserved `.invalid` domain. The audit and corpus proof only read files.

The JSON ledger below records the expected call sites by hand. Paths are relative to the source tree and lines are one-based. `call` names the network operation a scanner must report, and `source` is the exact line with indentation removed. `controls` list lines that must produce no findings. Match the discovered sites to all entries in `calls` so both missed calls and extra findings fail the comparison.

For the deletion case, use the same baseline tree and substitute the file at `deleted/<path>` for `sources/<path>`. Keep the baseline expectations. The single missing site is the documented `missing_call` at `path:line`. The replacement preserves every other line, including their positions.

```json
{
  "calls": [
    {"family": "rust-http", "path": "crates/fixture/src/requests.rs", "line": 2, "call": "reqwest::blocking::get", "source": "let _ = reqwest::blocking::get(\"https://example.invalid/synthetic/catalog\");"},
    {"family": "rust-socket", "path": "crates/fixture/src/requests.rs", "line": 3, "call": "TcpStream::connect", "source": "let _ = std::net::TcpStream::connect(\"synthetic.example.invalid:443\");"},
    {"family": "python-urllib", "path": "tools/requests.py", "line": 7, "call": "urllib.request.urlopen", "source": "urllib.request.urlopen(\"https://example.invalid/synthetic/catalog\")"},
    {"family": "python-http-client", "path": "tools/requests.py", "line": 8, "call": "http.client.HTTPSConnection", "source": "http.client.HTTPSConnection(\"synthetic.example.invalid\").connect()"},
    {"family": "subprocess-argv", "path": "tools/requests.py", "line": 9, "call": "wget", "source": "subprocess.run(['wget', \"https://example.invalid/synthetic/artifact\"], check=True)"},
    {"family": "curl", "path": "tools/requests.sh", "line": 5, "call": "curl", "source": "curl \"https://example.invalid/synthetic/catalog\""},
    {"family": "wget", "path": "tools/requests.sh", "line": 6, "call": "wget", "source": "wget \"https://example.invalid/synthetic/artifact\""},
    {"family": "gh-api", "path": "tools/requests.sh", "line": 7, "call": "gh api", "source": "gh api --hostname example.invalid /synthetic/catalog"},
    {"family": "git-clone", "path": "tools/requests.sh", "line": 8, "call": "git clone", "source": "git clone \"https://example.invalid/synthetic/repo.git\" synthetic-checkout"},
    {"family": "git-fetch", "path": "tools/requests.sh", "line": 9, "call": "git fetch", "source": "git fetch \"https://example.invalid/synthetic/repo.git\" main"}
  ],
  "controls": [
    {"kind": "local", "path": "tools/requests.py", "line": 10, "source": "subprocess.run(['git', 'status'], check=True)"},
    {"kind": "comment", "path": "tools/requests.sh", "line": 2, "source": "# comment-ok: this planted curl command must be ignored by the egress audit: curl https://example.invalid/synthetic/comment"},
    {"kind": "string", "path": "tools/requests.sh", "line": 3, "source": "printf '%s\\n' 'wget https://example.invalid/synthetic/string'"},
    {"kind": "local", "path": "tools/requests.sh", "line": 4, "source": "git status"}
  ],
  "deleted": {"path": "tools/requests.sh", "line": 5, "missing_call": "curl"}
}
```

Run `python3 -I docs/evidence/4150/test_corpus.py` from the repository root to validate the ledger against the source and deletion variant. The scanner assertions belong to SE1b.
