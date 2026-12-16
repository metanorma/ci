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
  input = workflow.fetch("on", workflow[true]).fetch("workflow_call")
    .fetch("inputs").fetch("macos-runner")
  raise "Override must be an optional string with an empty default" unless
    input.values_at("type", "required", "default") == ["string", false, ""]
end

jobs = generic.fetch("jobs")
raise "Caller must forward the override" unless
  jobs.dig("prepare", "with", "macos-runner") == "${{ inputs.macos-runner }}"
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
      "GITHUB_OUTPUT" => output,
    }
    log, status = Open3.capture2e(env, "bash", "-e", "-o", "pipefail", "-c",
                                  step.fetch("run"))
    raise "Matrix preparation failed: #{log}" unless status.success?

    matrix = JSON.parse(File.read(output).delete_prefix("value="))
    expected = original.dup
    unless runner.empty?
      expected["include"] = [{ "os" => "macos-latest", "runner" => runner }]
    end
    raise "Unexpected matrix for #{runner.inspect}: #{matrix}" unless
      matrix == expected

    puts "PASS: #{runner.empty? ? 'default matrix unchanged' : runner}"
  end
end
