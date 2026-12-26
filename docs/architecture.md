# Architecture

A run is a straight line. Each step is one module, and only `pipeline.py` knows the order.

```
sources/  →  cluster  →  backends/  →  scoring  →  store  →  render  →  notify, social
fetch        fold        judge         decide      data/     site/      digests, posts
             duplicates  (the model)   (your code)
```

| Module | Job |
|---|---|
| `config.py` | Reads and validates `radar.toml`; `lint` warns about wording the model misreads |
| `sources/` | One file per source, each returning `Paper` objects. `collect` merges them, and a source that breaks is recorded, not fatal |
| `questions.py` | Turns interests, exclusions and signals into the questions the model answers |
| `backends/` | One file per provider. `base.py` holds what they share: retries, pacing, usage records, the error type |
| `scoring.py`, `screening.py` | Turn answers into a decision. No model calls |
| `store.py` | The only module that knows the file layout of `data/` |
| `pipeline.py` | `run` (daily), `run_screening` (reviews), `rebuild_site`, and the checks on past runs: `is_due`, `empty_alert`, `source_alerts` |
| `render.py` | HTML and RSS from stored decisions. The site can always be rebuilt from `data/` |
| `cli.py`, `mcp_server.py` | Entry points. They hold no logic of their own |

## Rules the design depends on

- **`data/` is the source of truth.** The site is derived from it and is never committed.
  The formats are a public contract: old files must keep loading.
- **Paid work is saved before anything can fail.** Usage is written even when a run aborts,
  decisions made before a fatal error are kept, and the workflow commits `data/` even when
  a step fails.
- **Running twice is safe.** Papers already judged are skipped, posts already sent are
  recorded, and `paper-radar due` lets a scheduler ask as often as it likes.
- **A fork must not inherit another radar's history.** The defaults (`data/`, `site/`)
  belong to the fork. This repository keeps its own radars in `data/mine/` and
  `data/public/`.
- **No runtime dependencies.** Standard library only.

## Adding a judge

Subclass `HTTPJudge` in a new file under `backends/`, and write `_decide`: call
`self.http.request(...)`, append `response_usage(...)` to `records`, and return a
validated `JevResult`. Raise `JevError` for an answer you cannot use rather than guessing.
Then register the backend in `make_backend`, `KEY_ENV` and `DEFAULT_MODELS`, in
`BACKENDS` in `config.py`, and in the `env:` blocks of `radar.yml` and `action.yml`.
