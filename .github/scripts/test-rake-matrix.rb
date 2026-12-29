# frozen_string_literal: true

# Run with ruby .github/scripts/test-rake-matrix.rb (requires bash and jq).
require "json"
require "open3"
require "tmpdir"
require "yaml"

root = File.expand_path("../..", __dir__)
workflows = File.join(root, ".github/workflows")
generic = YAML.load_file(File.join(workflows, "generic-rake.yml"))
prepare = YAML.load_file(File.join(workflows, "prepare-rake.yml"))
original = JSON.parse(File.read(File.join(workflows, "ruby-matrix.json")))

[generic, prepare].each do |workflow|
  call = workflow.fetch("on", workflow[true]).fetch("workflow_call")
  inputs = call.fetch("inputs")
  input = inputs.fetch("macos-runner")
  raise "Override must be an optional string with an empty default" unless
    input.values_at("type", "required", "default") == ["string", false, ""]
  required = inputs.fetch("required-rubies")
  raise "required-rubies must be an optional string defaulting to []" unless
    required.values_at("type", "required", "default") == ["string", false, "[]"]
  excluded = inputs.fetch("excluded-rubies")
  raise "excluded-rubies must be an optional string defaulting to []" unless
    excluded.values_at("type", "required", "default") == ["string", false, "[]"]
end

jobs = generic.fetch("jobs")
raise "Caller must forward the override" unless
  jobs.dig("prepare", "with", "macos-runner") == "${{ inputs.macos-runner }}"
raise "Caller must forward required-rubies" unless
  jobs.dig("prepare", "with",
           "required-rubies") == "${{ inputs.required-rubies }}"
raise "Caller must forward excluded-rubies" unless
  jobs.dig("prepare", "with",
           "excluded-rubies") == "${{ inputs.excluded-rubies }}"
raise "Runner override must control scheduling" unless
  jobs.dig("rake", "runs-on") == "${{ matrix.runner || matrix.os }}"
raise "Required check names must stay stable" unless
  jobs.dig("rake",
           "name") == "Test on Ruby ${{ matrix.ruby.version }} ${{ matrix.os }}"

step = prepare.dig("jobs", "prepare", "steps").find do |item|
  item["id"] == "matrix"
end
raise "Input must be passed through the environment" unless
  step.dig("env", "MACOS_RUNNER") == "${{ inputs.macos-runner }}"
raise "excluded-rubies must be passed through the environment" unless
  step.dig("env", "EXCLUDED_RUBIES") == "${{ inputs.excluded-rubies }}"

windows_missing_json = step.dig("env", "WINDOWS_UNAVAILABLE_RUBIES")
windows_missing = JSON.parse(windows_missing_json)
raise "WINDOWS_UNAVAILABLE_RUBIES must be a JSON array of Ruby versions" unless
  windows_missing.is_a?(Array) && windows_missing.all?(String)

windows_excludes = original.fetch("os").grep(/\Awindows-/).flat_map do |os|
  original.fetch("ruby").select { |r| windows_missing.include?(r["version"]) }
    .map { |ruby| { "os" => os, "ruby" => ruby } }
end

# `mswin-<version>` rows are the Windows-only MSVC builds (setup-ruby
# refuses mswin on any other runner): every non-Windows OS excludes them.
mswin_excludes = original.fetch("os").grep_v(/\Awindows-/).flat_map do |os|
  original.fetch("ruby").select { |r| r["version"].start_with?("mswin-") }
    .map { |ruby| { "os" => os, "ruby" => ruby } }
end
raise "ruby-matrix.json must carry an experimental mswin-4.1 row" unless
  original.fetch("ruby").any? do |r|
    r["version"] == "mswin-4.1" && r["experimental"] == true
  end

# The committed matrix, plus the exclude list the workflow adds when a Ruby
# has no Windows build or is a Windows-only mswin build.
with_excludes = lambda do |matrix, excludes|
  copy = matrix.merge({})
  copy["exclude"] = excludes unless excludes.empty?
  copy
end

Dir.mktmpdir("rake-matrix") do |dir|
  shared = prepare.dig("jobs", "prepare", "steps").find do |item|
    item["id"] == "shared"
  end
  raise "prepare-rake must fetch the shared files in a `shared` step" unless
    shared

  # Exercise the workflow's actual shell with the committed matrix, offline.
  # The curl stub speaks the fetch step's `curl -sSL -o DEST -w '%{http_code}'
  # URL` shape and can serve a non-JSON CDN page for the first CURL_FAILURES
  # calls to drive the retry/validation path.
  curl = File.join(dir, "curl")
  File.write(curl, <<~'SH')
    #!/bin/sh
    out=""
    url=""
    while [ $# -gt 0 ]; do
      case "$1" in
        -o) out="$2"; shift 2 ;;
        -w) shift 2 ;;
        -*) shift ;;
        *) url="$1"; shift ;;
      esac
    done
    case "$url" in
      *ruby-matrix.json) src="$MATRIX_FIXTURE" ;;
      *config.json) src="$CONFIG_FIXTURE" ;;
      *) src="$MATRIX_FIXTURE" ;;
    esac
    if [ -n "$CURL_FAILURES" ]; then
      n=$(cat "$CURL_COUNT_FILE" 2>/dev/null || echo 0)
      n=$((n + 1))
      echo "$n" > "$CURL_COUNT_FILE"
      if [ "$n" -le "$CURL_FAILURES" ]; then
        printf '<?xml version="1.0"?><Error><Code>SlowDown</Code>%0400d\n' 0 > "$out"
        printf '200'
        exit 0
      fi
    fi
    cat "$src" > "$out"
    printf '200'
  SH
  File.chmod(0o755, curl)
  # Retries back off with `sleep 2`; a no-op sleep keeps the test fast.
  File.write(File.join(dir, "sleep"), "#!/bin/sh\nexit 0\n")
  File.chmod(0o755, File.join(dir, "sleep"))
  shared_env = {
    "PATH" => "#{dir}:#{ENV.fetch('PATH')}",
    "MATRIX_FIXTURE" => File.join(workflows, "ruby-matrix.json"),
    "CONFIG_FIXTURE" => File.join(workflows, "config.json"),
    "RUNNER_TEMP" => dir,
  }
  fetch_shared = lambda do |env|
    log, status = Open3.capture2e(shared_env.merge(env), "bash", "-e",
                                  "-o", "pipefail", "-c",
                                  shared.fetch("run"))
    raise "Shared fetch failed: #{log}" unless status.success?
  end
  fetch_shared.call({})

  ["", "macos-15-intel", "macos-latest"].each do |runner|
    output = File.join(dir, "output")
    File.write(output, "")
    env = shared_env.merge(
      "MACOS_RUNNER" => runner,
      "WINDOWS_UNAVAILABLE_RUBIES" => windows_missing_json,
      "REQUIRED_RUBIES" => "[]",
      "GITHUB_OUTPUT" => output,
    )
    log, status = Open3.capture2e(env, "bash", "-e", "-o", "pipefail", "-c",
                                  step.fetch("run"))
    raise "Matrix preparation failed: #{log}" unless status.success?

    matrix = JSON.parse(File.read(output).delete_prefix("value="))
    expected = with_excludes.call(original, windows_excludes + mswin_excludes)
    unless runner.empty?
      expected["include"] = [{ "os" => "macos-latest", "runner" => runner }]
    end
    raise "Unexpected matrix for #{runner.inspect}: #{matrix}" unless
      matrix == expected

    if runner.empty?
      # mswin-4.1 is the Windows-only MSVC build: it must keep its Windows
      # leg and be excluded everywhere else.
      mswin_excluded = matrix.fetch("exclude").select do |e|
        e.dig("ruby", "version") == "mswin-4.1"
      end
      raise "mswin-4.1 must be excluded from every non-Windows OS" unless
        mswin_excluded.map { |e| e["os"] }.sort ==
          original.fetch("os").grep_v(/\Awindows-/).sort
      raise "mswin-4.1 must keep its Windows leg" if
        mswin_excluded.any? { |e| e["os"].start_with?("windows-") }

      puts "PASS: mswin-4.1 runs on Windows only"
    end

    puts "PASS: #{runner.empty? ? 'default matrix' : runner}"
  end

  # The exclusion follows the env list whatever the committed value is:
  # drive it with a Ruby the committed list does not name.
  output = File.join(dir, "output-exclude")
  File.write(output, "")
  env = shared_env.merge(
    "MACOS_RUNNER" => "",
    "WINDOWS_UNAVAILABLE_RUBIES" => '["4.0"]',
    "REQUIRED_RUBIES" => "[]",
    "GITHUB_OUTPUT" => output,
  )
  log, status = Open3.capture2e(env, "bash", "-e", "-o", "pipefail", "-c",
                                step.fetch("run"))
  raise "Windows-exclusion matrix failed: #{log}" unless status.success?

  matrix = JSON.parse(File.read(output).delete_prefix("value="))
  exclude = matrix.fetch("exclude")
  raise "Windows 4.0 must be excluded when it is listed unavailable" unless
    exclude.any? do |e|
      e["os"].start_with?("windows-") && e.dig("ruby", "version") == "4.0"
    end
  raise "A Ruby outside the list must keep its Windows leg" if
    exclude.any? do |e|
      e["os"].start_with?("windows-") && e.dig("ruby", "version") == "3.4"
    end

  puts "PASS: a Windows-unavailable Ruby is excluded from the Windows legs"

  # required-rubies promotes the caller-named Ruby out of the experimental
  # lane (continue-on-error) without moving the shared matrix for anyone
  # else.
  output = File.join(dir, "output-required")
  File.write(output, "")
  env = shared_env.merge(
    "MACOS_RUNNER" => "",
    "WINDOWS_UNAVAILABLE_RUBIES" => windows_missing_json,
    "REQUIRED_RUBIES" => '["4.1"]',
    "GITHUB_OUTPUT" => output,
  )
  log, status = Open3.capture2e(env, "bash", "-e", "-o", "pipefail", "-c",
                                step.fetch("run"))
  raise "Required-rubies matrix failed: #{log}" unless status.success?

  matrix = JSON.parse(File.read(output).delete_prefix("value="))
  promoted = original.fetch("ruby").map do |ruby|
    ruby["version"] == "4.1" ? ruby.merge("experimental" => false) : ruby
  end
  required_excludes = original.fetch("os").grep(/\Awindows-/).flat_map do |os|
    promoted.select { |r| windows_missing.include?(r["version"]) }
      .map { |ruby| { "os" => os, "ruby" => ruby } }
  end
  expected = with_excludes.call(original.merge("ruby" => promoted),
                                required_excludes + mswin_excludes)
  raise "Unexpected required-rubies matrix: #{matrix}" unless matrix == expected
  raise "4.1 must be a required leg" unless
    matrix.fetch("ruby").any? do |r|
      r["version"] == "4.1" && r["experimental"] == false
    end
  # `required-rubies` names Ruby versions: the `mswin-4.1` row is a
  # separate Windows-only build and stays experimental.
  raise "required-rubies must not promote mswin-4.1" unless
    matrix.fetch("ruby").any? do |r|
      r["version"] == "mswin-4.1" && r["experimental"] == true
    end

  puts "PASS: required-rubies promotes 4.1"

  # excluded-rubies drops the named Ruby rows from the matrix before the OS
  # cross product: a repository whose native dependencies do not build under
  # MSVC opts out of the Windows-only mswin-4.1 row entirely.
  output = File.join(dir, "output-excluded")
  File.write(output, "")
  env = shared_env.merge(
    "MACOS_RUNNER" => "",
    "WINDOWS_UNAVAILABLE_RUBIES" => windows_missing_json,
    "REQUIRED_RUBIES" => "[]",
    "EXCLUDED_RUBIES" => '["mswin-4.1"]',
    "GITHUB_OUTPUT" => output,
  )
  log, status = Open3.capture2e(env, "bash", "-e", "-o", "pipefail", "-c",
                                step.fetch("run"))
  raise "Excluded-rubies matrix failed: #{log}" unless status.success?

  matrix = JSON.parse(File.read(output).delete_prefix("value="))
  raise "excluded-rubies must drop mswin-4.1 from .ruby" if
    matrix.fetch("ruby").any? { |r| r["version"].start_with?("mswin-") }
  remaining = original.fetch("ruby").reject { |r| r["version"] == "mswin-4.1" }
  expected = with_excludes.call(
    original.merge("ruby" => remaining),
    original.fetch("os").grep(/\Awindows-/).flat_map do |os|
      remaining.select { |r| windows_missing.include?(r["version"]) }
        .map { |ruby| { "os" => os, "ruby" => ruby } }
    end,
  )
  raise "Unexpected excluded-rubies matrix: #{matrix}" unless matrix == expected
  raise "excluded-rubies must leave no mswin exclude rows" if
    matrix.fetch("exclude", []).any? do |e|
      e.dig("ruby", "version") == "mswin-4.1"
    end

  puts "PASS: excluded-rubies drops mswin-4.1 from every OS"

  # Excluding an ordinary Ruby drops its rows on every OS (and the
  # Windows-unavailable exclude entries that named it).
  output = File.join(dir, "output-excluded-40")
  File.write(output, "")
  env = shared_env.merge(
    "MACOS_RUNNER" => "",
    "WINDOWS_UNAVAILABLE_RUBIES" => windows_missing_json,
    "REQUIRED_RUBIES" => "[]",
    "EXCLUDED_RUBIES" => '["4.0"]',
    "GITHUB_OUTPUT" => output,
  )
  log, status = Open3.capture2e(env, "bash", "-e", "-o", "pipefail", "-c",
                                step.fetch("run"))
  raise "Excluded-rubies 4.0 matrix failed: #{log}" unless status.success?

  matrix = JSON.parse(File.read(output).delete_prefix("value="))
  raise "excluded-rubies must drop 4.0 from .ruby" if
    matrix.fetch("ruby").any? { |r| r["version"] == "4.0" }
  raise "excluded-rubies must not leave a 4.0 exclude entry" if
    matrix.fetch("exclude", []).any? { |e| e.dig("ruby", "version") == "4.0" }

  puts "PASS: excluded-rubies drops an ordinary Ruby from every OS"

  # monorepo-per-gem-rake.yml builds its matrices by its own code path.
  monorepo = YAML.load_file(File.join(workflows, "monorepo-per-gem-rake.yml"))
  steps = monorepo.dig("jobs", "prepare", "steps")
  mono_shared = steps.find { |item| item["id"] == "shared" }
  raise "monorepo-per-gem-rake must fetch the shared files in a `shared` step" unless
    mono_shared

  ruby_step = steps.find { |item| item["id"] == "ruby_matrix" }
  combined_step = steps.find { |item| item["id"] == "combined_matrix" }
  raise "Monorepo must skip the same Windows Rubies as prepare-rake" unless
    ruby_step.dig("env", "WINDOWS_UNAVAILABLE_RUBIES") == windows_missing_json
  mono_call = monorepo.fetch("on", monorepo[true]).fetch("workflow_call")
  mono_excluded = mono_call.fetch("inputs").fetch("excluded-rubies")
  raise "monorepo-per-gem-rake: excluded-rubies must be an optional string defaulting to []" unless
    mono_excluded.values_at("type", "required", "default") == ["string", false, "[]"]
  raise "Monorepo must pass excluded-rubies through the environment" unless
    ruby_step.dig("env", "EXCLUDED_RUBIES") == "${{ inputs.excluded-rubies }}"

  log, status = Open3.capture2e(shared_env, "bash", "-e", "-o", "pipefail",
                                "-c", mono_shared.fetch("run"))
  raise "Monorepo shared fetch failed: #{log}" unless status.success?

  output = File.join(dir, "monorepo-output")
  File.write(output, "")
  env = shared_env.merge(
    "WINDOWS_UNAVAILABLE_RUBIES" => windows_missing_json,
    "GITHUB_OUTPUT" => output,
  )
  log, status = Open3.capture2e(env, "bash", "-e", "-o", "pipefail", "-c",
                                ruby_step.fetch("run"))
  raise "Monorepo ruby matrix failed: #{log}" unless status.success?

  ruby_value = File.read(output).strip.delete_prefix("value=")
  raise "Unexpected monorepo ruby matrix: #{ruby_value}" unless
    JSON.parse(ruby_value) == with_excludes.call(original, windows_excludes + mswin_excludes)

  puts "PASS: monorepo ruby matrix matches prepare-rake"

  gems = %w[alpha beta]
  File.write(output, "")
  run = combined_step.fetch("run")
    .gsub("${{ steps.ruby_matrix.outputs.value }}", ruby_value)
    .gsub("${{ steps.gems_matrix.outputs.value }}", JSON.generate(gems))
  log, status = Open3.capture2e(env, "bash", "-e", "-o", "pipefail", "-c", run)
  raise "Monorepo combined matrix failed: #{log}" unless status.success?

  include = JSON.parse(File.read(output).strip.delete_prefix("value="))
    .fetch("include")
  expected = gems.flat_map do |gem|
    original.fetch("ruby").flat_map do |ruby|
      original.fetch("os").filter_map do |os|
        next if windows_excludes.include?({ "os" => os, "ruby" => ruby })
        next if mswin_excludes.include?({ "os" => os, "ruby" => ruby })

        { "gem" => gem, "ruby" => ruby, "os" => os }
      end
    end
  end
  raise "Unexpected monorepo combined matrix: #{include}" unless
    include == expected
  windows_41 = include.any? do |e|
    e["os"].start_with?("windows-") && e.dig("ruby", "version") == "4.1"
  end
  raise "Combined matrix Windows Ruby 4.1 must follow WINDOWS_UNAVAILABLE_RUBIES" unless
    windows_41 == !windows_missing.include?("4.1")
  mswin_combined = include.select do |e|
    e.dig("ruby", "version") == "mswin-4.1"
  end
  raise "Combined matrix must keep mswin-4.1 on Windows only" unless
    mswin_combined.any? && mswin_combined.all? { |e| e["os"].start_with?("windows-") }

  puts "PASS: monorepo combined matrix follows the Windows-unavailable list"

  # excluded-rubies applies to monorepo-per-gem-rake's own jq path too.
  output = File.join(dir, "monorepo-excluded-output")
  File.write(output, "")
  env = shared_env.merge(
    "WINDOWS_UNAVAILABLE_RUBIES" => windows_missing_json,
    "EXCLUDED_RUBIES" => '["mswin-4.1"]',
    "GITHUB_OUTPUT" => output,
  )
  log, status = Open3.capture2e(env, "bash", "-e", "-o", "pipefail", "-c",
                                ruby_step.fetch("run"))
  raise "Monorepo excluded ruby matrix failed: #{log}" unless status.success?

  excluded_ruby_value = File.read(output).strip.delete_prefix("value=")
  excluded_matrix = JSON.parse(excluded_ruby_value)
  raise "Monorepo must drop excluded mswin-4.1 from .ruby" if
    excluded_matrix.fetch("ruby").any? { |r| r["version"].start_with?("mswin-") }

  File.write(output, "")
  run = combined_step.fetch("run")
    .gsub("${{ steps.ruby_matrix.outputs.value }}", excluded_ruby_value)
    .gsub("${{ steps.gems_matrix.outputs.value }}", JSON.generate(gems))
  log, status = Open3.capture2e(env, "bash", "-e", "-o", "pipefail", "-c", run)
  raise "Monorepo excluded combined matrix failed: #{log}" unless status.success?

  excluded_include = JSON.parse(File.read(output).strip.delete_prefix("value="))
    .fetch("include")
  raise "Monorepo combined matrix must drop excluded mswin-4.1" if
    excluded_include.any? do |e|
      e.dig("ruby", "version").to_s.start_with?("mswin-")
    end

  puts "PASS: monorepo-per-gem-rake drops excluded rubies"

  # Every sibling rake template that delegates to prepare-rake exposes
  # excluded-rubies and forwards it.
  prepare_forwarders = %w[
    graphviz-rake.yml libreoffice-rake.yml mn-processor-rake.yml
    monorepo-rake.yml xml2rfc-rake.yml
  ]
  prepare_forwarders.each do |file|
    workflow = YAML.load_file(File.join(workflows, file))
    call = workflow.fetch("on", workflow[true]).fetch("workflow_call")
    input = call.fetch("inputs").fetch("excluded-rubies")
    raise "#{file}: excluded-rubies must be an optional string defaulting to []" unless
      input.values_at("type", "required", "default") == ["string", false, "[]"]
    raise "#{file}: must forward excluded-rubies to prepare-rake" unless
      workflow.dig("jobs", "prepare", "with",
                   "excluded-rubies") == "${{ inputs.excluded-rubies }}"
  end

  # mn-processor-rake builds its template/sample matrices in the
  # build-matrices job from the raw shared file.
  mn = YAML.load_file(File.join(workflows, "mn-processor-rake.yml"))
  raise "mn-processor-rake must pass excluded-rubies to build-matrices" unless
    mn.dig("jobs", "build-matrices", "env", "EXCLUDED_RUBIES") ==
      "${{ inputs.excluded-rubies }}"
  mn.dig("jobs", "build-matrices", "steps").each do |item|
    next unless item["id"].to_s.start_with?("build-")

    raise "mn-processor-rake #{item['id']} must apply excluded-rubies in jq" unless
      item.fetch("run").include?("--argjson excluded")
  end

  puts "PASS: sibling rake templates expose and apply excluded-rubies"

  # Drive mn-processor-rake's build-matrices jq: the raw template matrix
  # drops excluded versions, the sample matrix picks the first remaining
  # non-experimental Ruby.
  mn_dir = File.join(dir, "mn-processor")
  Dir.mkdir(mn_dir)
  File.write(File.join(mn_dir, "ruby-matrix.json"),
             File.read(File.join(workflows, "ruby-matrix.json")))
  mn_step = ->(id) do
    mn.dig("jobs", "build-matrices", "steps").find { |i| i["id"] == id }
  end
  templates_fixture = File.join(mn_dir, "templates-matrix-part.json")
  File.write(templates_fixture,
             JSON.generate({ "type" => ["iso"], "doctype" => ["article"] }))
  mn_output = File.join(mn_dir, "templates-output")
  File.write(mn_output, "")
  templates_run = mn_step.call("build-templates-matrix").fetch("run")
    .gsub("${{ inputs.templates-matrix-json-file }}", templates_fixture)
  log, status = Open3.capture2e(
    { "FLAVOR" => "cli", "EXCLUDED_RUBIES" => '["mswin-4.1"]',
      "GITHUB_OUTPUT" => mn_output },
    "bash", "-e", "-o", "pipefail", "-c", templates_run, chdir: mn_dir,
  )
  raise "mn-processor template matrix failed: #{log}" unless status.success?

  templates_matrix = JSON.parse(File.read(mn_output).strip.delete_prefix("matrix="))
  raise "mn-processor templates must drop excluded mswin-4.1" if
    templates_matrix.fetch("ruby").any? do |r|
      r["version"].start_with?("mswin-")
    end
  raise "mn-processor templates must leave no mswin exclude rows" if
    templates_matrix.fetch("exclude", []).any? do |e|
      e.dig("ruby", "version") == "mswin-4.1"
    end

  samples_fixture = File.join(mn_dir, "samples-matrix-part.json")
  File.write(samples_fixture,
             JSON.generate({ "flavor" => [{ "id" => "cli",
                                            "experimental" => false }] }))
  mn_output = File.join(mn_dir, "samples-output")
  File.write(mn_output, "")
  samples_run = mn_step.call("build-samples-matrix").fetch("run")
    .gsub("${{ inputs.samples-matrix-json-file }}", samples_fixture)
  log, status = Open3.capture2e(
    { "FLAVOR" => "cli", "EXCLUDED_RUBIES" => '["3.4"]',
      "GITHUB_OUTPUT" => mn_output },
    "bash", "-e", "-o", "pipefail", "-c", samples_run, chdir: mn_dir,
  )
  raise "mn-processor samples matrix failed: #{log}" unless status.success?

  samples_matrix = JSON.parse(File.read(mn_output).strip.delete_prefix("matrix="))
  raise "mn-processor samples matrix must honour excluded-rubies" unless
    samples_matrix.fetch("ruby").map { |r| r["version"] } == ["4.0"]

  puts "PASS: mn-processor-rake matrices honour excluded-rubies"

  # Every job that runs the shared matrix must force the ruby platform for
  # the mswin-4.1 legs before setup-ruby's bundler-cache runs: no ucrt
  # platform gems match the MSVC ABI, so dependencies build from source.
  mswin_env = "${{ matrix.ruby.version == 'mswin-4.1' && 'true' || '' }}"
  mswin_jobs = {
    "generic-rake.yml" => %w[rake],
    "monorepo-rake.yml" => %w[rake],
    "xml2rfc-rake.yml" => %w[rake],
    "libreoffice-rake.yml" => %w[rake],
    "graphviz-rake.yml" => %w[rake],
    "mn-processor-rake.yml" => %w[rake test-templates],
    "monorepo-per-gem-rake.yml" => %w[rake-traditional rake-monorepo],
  }
  mswin_jobs.each do |file, job_names|
    workflow = YAML.load_file(File.join(workflows, file))
    job_names.each do |job_name|
      env = workflow.dig("jobs", job_name, "env", "BUNDLE_FORCE_RUBY_PLATFORM")
      raise "#{file} #{job_name}: mswin-4.1 legs need BUNDLE_FORCE_RUBY_PLATFORM" unless
        env == mswin_env
    end
  end

  puts "PASS: shared-matrix jobs force the ruby platform for mswin-4.1"

  # A bad CDN body on the first fetches is retried until valid JSON arrives
  # (ci#612/#613): two warnings, then the real matrix on attempt 3.
  counter = File.join(dir, "curl-count-retry")
  File.write(counter, "0")
  retry_env = shared_env.merge(
    "CURL_FAILURES" => "2",
    "CURL_COUNT_FILE" => counter,
  )
  File.write(File.join(dir, "ruby-matrix.json"), "")
  log, status = Open3.capture2e(retry_env, "bash", "-e", "-o", "pipefail",
                                "-c", shared.fetch("run"))
  raise "Retried fetch failed: #{log}" unless status.success?
  raise "Retried fetch did not recover the matrix" unless
    File.read(File.join(dir, "ruby-matrix.json")) ==
      File.read(File.join(workflows, "ruby-matrix.json"))
  raise "Retry should warn once per bad attempt: #{log}" unless
    log.scan("::warning::").length == 2

  puts "PASS: non-JSON responses are retried until the matrix arrives"

  # A persistently bad body fails the step after 5 attempts with the body
  # and the URL shown.
  counter = File.join(dir, "curl-count-fail")
  File.write(counter, "0")
  log, status = Open3.capture2e(
    shared_env.merge("CURL_FAILURES" => "99", "CURL_COUNT_FILE" => counter),
    "bash", "-e", "-o", "pipefail", "-c", shared.fetch("run"),
  )
  raise "Persistent bad body must fail the step" if status.success?
  raise "Failure must name the URL: #{log}" unless
    log.include?("raw.githubusercontent.com/metanorma/ci/main/.github/workflows/ruby-matrix.json")
  raise "Failure must show the body: #{log}" unless
    log.include?("<Error><Code>SlowDown</Code>")
  raise "Fetch must stop after 5 attempts: #{log}" unless
    File.read(counter).to_i == 5

  puts "PASS: a persistent non-JSON body fails loudly after 5 attempts"
end
