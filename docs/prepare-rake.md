# prepare-rake.yml

Reusable workflow that prepares the test environment: detects tags, foreign PRs, resolves the test matrix, and checks repository visibility.

Called internally by `generic-rake.yml`. You should not need to call this directly.

## Inputs

| Input | Required | Default | Description |
|-------|----------|---------|-------------|
| `macos-runner` | no | `''` | Add a `runner` override to each macOS matrix leg using `include`. Empty returns the existing matrix unchanged. |
| `required-rubies` | no | `'[]'` | JSON array of Ruby versions the caller requires, e.g. `'["4.1"]'`. Those entries lose the shared `experimental: true` flag, so their legs run without `continue-on-error` and a failure fails the matrix. Empty keeps the shared flags. |
| `excluded-rubies` | no | `'[]'` | JSON array of Ruby versions to drop from the caller's matrix on every OS, e.g. `'["mswin-4.1"]'`. The named rows vanish from `.ruby` before the OS cross product. Empty keeps the shared matrix unchanged. |
| `rspec-shards` | no | `1` | Split the rspec suite across this many shards per matrix leg: the matrix gains a `shard` dimension `1..N` (metanorma#2105). 1 leaves the matrix unchanged. |

The logical `os` label stays unchanged so callers retain their check names.
Consumers opting into the override must use `${{ matrix.runner || matrix.os }}`
for `runs-on`, as `generic-rake.yml` does.

## Outputs

| Output | Description |
|--------|-------------|
| `head-tag` | The tag on HEAD, or empty if none. Set for both branch pushes (via `git tag --points-at HEAD`) and tag pushes (via `github.ref_name`). |
| `foreign-pr` | `"yes"` if this is a PR from a fork, `"no"` otherwise. |
| `matrix` | JSON string for `job.strategy.matrix` (Ruby versions × OSes, × shard indices when `rspec-shards` > 1). |
| `default-ruby-version` | Default Ruby version from [config.json](../.github/workflows/config.json). |
| `public` | `"true"` if the repository is public. |

## Matrix rows

`ruby-matrix.json` lists the Ruby versions; the `matrix` output is its
Ruby × OS product, minus any version in `excluded-rubies`, with two
exclusions:

- a version listed in `WINDOWS_UNAVAILABLE_RUBIES` (currently `4.1`, no
  RubyInstaller ucrt build) is excluded from the Windows legs;
- an `mswin-*` row (the Windows-only MSVC build, e.g. `mswin-4.1`) is
  excluded from every non-Windows OS.

A caller that cannot build a native dependency under MSVC passes
`excluded-rubies: '["mswin-4.1"]'` (nokogiri / parsanol / sqlite3 do not
build under MSVC): the `mswin-4.1` row is dropped from `.ruby` before the
cross product, so no `mswin-4.1` leg is scheduled on any OS.
