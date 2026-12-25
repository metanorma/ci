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
end

jobs = generic.fetch("jobs")
raise "Caller must forward the override" unless
  jobs.dig("prepare", "with", "macos-runner") == "${{ inputs.macos-runner }}"
raise "Caller must forward required-rubies" unless
  jobs.dig("prepare", "with",
           "required-rubies") == "${{ inputs.required-rubies }}"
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

windows_missing_json = step.dig("env", "WINDOWS_UNAVAILABLE_RUBIES")
windows_missing = JSON.parse(windows_missing_json)
raise "Ruby 4.1 has no setup-ruby Windows build yet" unless
  windows_missing.include?("4.1")

windows_excludes = original.fetch("os").grep(/\Awindows-/).flat_map do |os|
  original.fetch("ruby").select { |r| windows_missing.include?(r["version"]) }
    .map { |ruby| { "os" => os, "ruby" => ruby } }
end
raise "Expected a Windows exclusion for Ruby 4.1" unless
  windows_excludes.any? { |e| e.dig("ruby", "version") == "4.1" }

Dir.mktmpdir("rake-matrix") do |dir|
  # Exercise the workflow's actual shell with the committed matrix, offline.
  curl = File.join(dir, "curl")
  File.write(curl, "#!/bin/sh\ncat \"$MATRIX_FIXTURE\"\n")
  File.chmod(0o755, curl)
  ["", "macos-15-intel", "macos-latest"].each do |runner|
    output = File.join(dir, "output")
    File.write(output, "")
    env = {
      "PATH" => "#{dir}:#{ENV.fetch('PATH')}",
      "MATRIX_FIXTURE" => File.join(workflows, "ruby-matrix.json"),
      "MACOS_RUNNER" => runner,
      "WINDOWS_UNAVAILABLE_RUBIES" => windows_missing_json,
      "REQUIRED_RUBIES" => "[]",
      "GITHUB_OUTPUT" => output,
    }
    log, status = Open3.capture2e(env, "bash", "-e", "-o", "pipefail", "-c",
                                  step.fetch("run"))
    raise "Matrix preparation failed: #{log}" unless status.success?

    matrix = JSON.parse(File.read(output).delete_prefix("value="))
    expected = original.merge("exclude" => windows_excludes)
    unless runner.empty?
      expected["include"] = [{ "os" => "macos-latest", "runner" => runner }]
    end
    raise "Unexpected matrix for #{runner.inspect}: #{matrix}" unless
      matrix == expected

    puts "PASS: #{runner.empty? ? 'default matrix unchanged' : runner}"
  end

  # required-rubies promotes the caller-named Ruby out of the experimental
  # lane (continue-on-error) without moving the shared matrix for anyone
  # else; the Windows skip still matches on the version, not the flag.
  output = File.join(dir, "output-required")
  File.write(output, "")
  env = {
    "PATH" => "#{dir}:#{ENV.fetch('PATH')}",
    "MATRIX_FIXTURE" => File.join(workflows, "ruby-matrix.json"),
    "MACOS_RUNNER" => "",
    "WINDOWS_UNAVAILABLE_RUBIES" => windows_missing_json,
    "REQUIRED_RUBIES" => '["4.1"]',
    "GITHUB_OUTPUT" => output,
  }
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
  expected = original.merge("ruby" => promoted,
                            "exclude" => required_excludes)
  raise "Unexpected required-rubies matrix: #{matrix}" unless matrix == expected
  raise "4.1 must be a required leg" unless
    matrix.fetch("ruby").any? do |r|
      r["version"] == "4.1" && r["experimental"] == false
    end
  raise "Windows 4.1 must stay excluded" unless
    required_excludes.any? { |e| e.dig("ruby", "version") == "4.1" }

  puts "PASS: required-rubies promotes 4.1 and keeps the Windows skip"

  # monorepo-per-gem-rake.yml builds its matrices by its own code path.
  monorepo = YAML.load_file(File.join(workflows, "monorepo-per-gem-rake.yml"))
  steps = monorepo.dig("jobs", "prepare", "steps")
  ruby_step = steps.find { |item| item["id"] == "ruby_matrix" }
  combined_step = steps.find { |item| item["id"] == "combined_matrix" }
  raise "Monorepo must skip the same Windows Rubies as prepare-rake" unless
    ruby_step.dig("env", "WINDOWS_UNAVAILABLE_RUBIES") == windows_missing_json

  output = File.join(dir, "monorepo-output")
  File.write(output, "")
  env = {
    "PATH" => "#{dir}:#{ENV.fetch('PATH')}",
    "MATRIX_FIXTURE" => File.join(workflows, "ruby-matrix.json"),
    "WINDOWS_UNAVAILABLE_RUBIES" => windows_missing_json,
    "GITHUB_OUTPUT" => output,
  }
  log, status = Open3.capture2e(env, "bash", "-e", "-o", "pipefail", "-c",
                                ruby_step.fetch("run"))
  raise "Monorepo ruby matrix failed: #{log}" unless status.success?

  ruby_value = File.read(output).strip.delete_prefix("value=")
  raise "Unexpected monorepo ruby matrix: #{ruby_value}" unless
    JSON.parse(ruby_value) == original.merge("exclude" => windows_excludes)

  puts "PASS: monorepo ruby matrix excludes Windows Rubies"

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

        { "gem" => gem, "ruby" => ruby, "os" => os }
      end
    end
  end
  raise "Unexpected monorepo combined matrix: #{include}" unless
    include == expected
  raise "Combined matrix still schedules Windows Ruby 4.1" if
    include.any? do |e|
      e["os"].start_with?("windows-") && e.dig("ruby", "version") == "4.1"
    end

  puts "PASS: monorepo combined matrix skips Windows Rubies"
end
