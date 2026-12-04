# locale-layer-gate.yml

Reusable workflow that fails the run when any tracked `*.gemspec` or `Gemfile` in the checkout (any depth, monorepos included) declares `twitter_cldr`, `cldr-plurals-runtime-rb` or references `TwitterCldr` again.

rhoella is the stack's locale layer — Fluent engine, sealed CLDR package, UCA collation, number config (rhoella/rhoella#24) — and twitter_cldr left every consumer (metanorma/isodoc#949). The gate is the durable half of that retirement (metanorma/ci#578).

Called by `generic-rake.yml`, so every gem on the shared rake template carries it without an edit. Repositories that do not use the template call it directly:

```yaml
jobs:
  locale-layer-gate:
    uses: metanorma/ci/.github/workflows/locale-layer-gate.yml@main
```

## Behaviour

- Scans `git ls-files` for `Gemfile` and `*.gemspec` files; a hit emits an `::error` naming the file and fails the job.
- Needs only `contents: read`; no secrets.
- Dispatchable by hand (`workflow_dispatch`) to scan a repository on demand.
