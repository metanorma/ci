# generic-rake.yml

Reusable workflow for running `bundle exec rake` across a Ruby version × OS test matrix.

## Usage

```yaml
# .github/workflows/rake.yml
name: rake
on:
  push:
    branches: [ master, main ]
    tags: [ v* ]
  pull_request:

jobs:
  rake:
    uses: metanorma/ci/.github/workflows/generic-rake.yml@main
    with:
      setup-tools: graphviz
    secrets:
      pat_token: ${{ secrets.METANORMA_CI_PAT_TOKEN }}
```

## Inputs

| Input | Required | Default | Description |
|-------|----------|---------|-------------|
| `macos-runner` | no | `''` | Override the macOS runner label, e.g. `macos-15-intel`. Empty keeps the shared matrix default. Check names remain unchanged. |
| `required-rubies` | no | `'[]'` | JSON array of Ruby versions the caller requires, e.g. `'["4.1"]'`. Those legs lose the shared `experimental: true` flag (`continue-on-error`) and a failure fails the matrix. Empty keeps the shared flags. |
| `excluded-rubies` | no | `'[]'` | JSON array of Ruby versions to drop from this caller's matrix on every OS, e.g. `'["mswin-4.1"]'`. The named rows vanish from the matrix before the OS cross product. Empty keeps the shared matrix. |
| `cascade` | no | `true` | When true, fire `tests-passed` / `do-release` repository_dispatch after the matrix. When false, skip the cascade job so callers can declare `permissions: contents: read` |
| `tests-passed-event` | no | `tests-passed` | Event name dispatched after tests pass (only when `cascade: true`) |
| `release-event` | no | `do-release` | Event name dispatched when tests pass on a tag ref (only when `cascade: true`) |
| `before-setup-ruby` | no | `''` | Command to run before Ruby setup |
| `after-setup-ruby` | no | `''` | Command to run after Ruby setup |
| `shell` | no | `bash` | Shell for running commands |
| `setup-tools` | no | `''` | Comma-separated tools: `graphviz,libreoffice,xml2rfc,exiftool,imagemagick,yq` |
| `submodules` | no | `recursive` | Checkout submodules: `true`, `false`, or `recursive` |
| `private-fonts` | no | `false` | Enable private fonts via fontist-repo-setup |
| `private-fonts-username` | no | `metanorma-ci` | Username for private fonts repository |
| `choco-cache` | no | `false` | Cache Chocolatey on Windows |
| `rspec-shards` | no | `1` | Split the rspec suite across this many shards per matrix leg (a `shard` dimension 1..N in the matrix). Each leg runs only its share via the repository's `spec:shard` rake task, writes rspec JSON for a timing summary (step summary + `rspec-timing-*` artifact) and reports the slowest files. 1 keeps `bundle exec rake` unchanged. |
| `spec-budget-minutes` | no | `0` | Wall-time budget in minutes for a test leg (per shard when sharded; the whole suite when unsharded with this option set): the leg fails when exceeded. 0 disables the budget. |
| `job-timeout-minutes` | no | `360` | Job-level timeout for each test matrix leg (minutes). Caps a hung spec below GitHub's 360-minute default. |
| `max-parallel` | no | `6` | Maximum number of matrix legs to run concurrently. Raise it alongside `rspec-shards` so the shards run in parallel. |

## Secrets

| Secret | Required | Description |
|--------|----------|-------------|
| `pat_token` | no | GitHub PAT for checkout and repository dispatch |

## Behavior

1. Calls `prepare-rake.yml` to resolve the test matrix.
2. Runs `bundle exec rake` across all Ruby versions and OSes.
   With `rspec-shards > 1` (or `spec-budget-minutes > 0`) each leg runs
   `bundle exec rake spec:shard` with `SPEC_SHARD`, `SPEC_SHARD_TOTAL`,
   `SPEC_JSON_OUT` and `SPEC_BUDGET_MINUTES`: the repository's `spec:shard`
   task runs its deterministic shard of the spec files, prints a timing
   summary (slowest files) to the job log and `$GITHUB_STEP_SUMMARY`, and
   fails when the wall-time budget is exceeded; the rspec JSON is uploaded
   as the `rspec-timing-*` artifact. metanorma's `script/spec_shard.rb`
   (metanorma#2105) is the reference implementation.
3. When `cascade: true` (default): on success, dispatches `tests-passed` event; if the ref is a tag (`refs/tags/v*`), also dispatches `do-release` (triggers the release pipeline).
4. When `cascade: false`: matrix only — no repository_dispatch. Callers may declare `permissions: contents: read`.

The test matrix is defined in [ruby-matrix.json](../.github/workflows/ruby-matrix.json).

### Override the macOS runner

To use an Intel runner when the default ARM64 pool has capacity problems:

```yaml
jobs:
  rake:
    uses: metanorma/ci/.github/workflows/generic-rake.yml@main
    with:
      macos-runner: macos-15-intel
```

GitHub lists `macos-15-intel` as a [standard Intel runner](https://docs.github.com/en/actions/reference/runners/github-hosted-runners),
and [ruby/setup-ruby](https://github.com/ruby/setup-ruby#supported-platforms) supports macOS 15.
The runner smoke test in `test-rake-matrix.yml` exercises Ruby 3.4 and 4.0 on this alternative.
The override applies to every macOS Ruby leg; Linux, Windows, Ruby versions,
experimental flags, and cascade behavior are unchanged. Job names still use the
shared matrix OS label (currently `macos-latest`), preserving required-check names.
Omit the input or set it to `''` to restore the shared default.

### Windows Ruby 4.1 (`mswin-4.1`)

Ruby 4.1 has no RubyInstaller ucrt build yet, so plain `4.1` stays out of the
Windows legs (`WINDOWS_UNAVAILABLE_RUBIES` in
[prepare-rake.yml](../.github/workflows/prepare-rake.yml)). Windows Ruby 4.1 is
covered instead by the `mswin-4.1` row in
[ruby-matrix.json](../.github/workflows/ruby-matrix.json): the MSVC build,
available in ruby/setup-ruby v1.351.0+, marked `experimental: true` until the
ucrt build ships. The matrix jq restricts `mswin-*` rows to the Windows legs
(setup-ruby refuses mswin on any other runner).

No ucrt platform gems match the mswin ABI, so Bundler must resolve the
ruby-platform gems and build dependencies from source: the shared workflows set
`BUNDLE_FORCE_RUBY_PLATFORM: ${{ matrix.ruby.version == 'mswin-4.1' && 'true' || '' }}`
at job level, before setup-ruby's bundler-cache runs.

When the RubyInstaller ucrt build becomes available, drop `4.1` from
`WINDOWS_UNAVAILABLE_RUBIES` and retire the `mswin-4.1` row. A consumer whose gem
cannot build a native dependency under MSVC keeps an explicit `mswin-4.1`
exclusion, documented in that repository's workflow.

### Excluding a Ruby version (`excluded-rubies`)

A repository that cannot install its bundle on a shared Ruby row opts out
with `excluded-rubies` (a JSON array of Ruby versions to drop from every OS
leg). For example, when native dependencies do not build under MSVC
(nokogiri / parsanol / sqlite3):

```yaml
jobs:
  rake:
    uses: metanorma/ci/.github/workflows/generic-rake.yml@main
    with:
      # nokogiri 1.20.0 native build fails under MSVC (libiconv configure error)
      excluded-rubies: '["mswin-4.1"]'
```

The named rows vanish from the matrix before the OS cross product, so no
leg is scheduled for them on any OS. Omit the input or leave it at `'[]'`
to keep the shared matrix unchanged. The sibling rake templates
(`graphviz-rake.yml`, `libreoffice-rake.yml`, `xml2rfc-rake.yml`,
`monorepo-rake.yml`, `monorepo-per-gem-rake.yml`, `mn-processor-rake.yml`)
expose the same input.

## Least-privilege caller (cascade off)

One reusable. One concern. Extended via the `cascade` input — no sibling reusable.

Cimas template: [`cimas-config/gh-actions/master/rake_test_only.yml`](../cimas-config/gh-actions/master/rake_test_only.yml)

```yaml
# master/rake_test_only.yml (thin caller)
permissions:
  contents: read
jobs:
  rake:
    uses: metanorma/ci/.github/workflows/generic-rake.yml@main
    with:
      cascade: false
```

### When to use cascade: false

- Sample repositories (`mn-samples-*`) that CI but do not gem-release.
- Model repositories (`metanorma-model-*`) that validate grammar/schema but do not gem-release.
- Any gem whose release is triggered externally rather than via `do-release`.

### When NOT to use cascade: false

Any gem mapped to a release template (`master/release.yml`, `master/release_manual_notes.yml`, etc.). Those consume the `do-release` event that only fires when `cascade: true`. Switching a release-participating repo to cascade-off silently breaks its release chain.

### How to switch

In the target repo's `cimas.yml` entry, replace the `master/rake.yml` mapping with `master/rake_test_only.yml`, then run the cimas sync wave. Reverse to restore cascade.
