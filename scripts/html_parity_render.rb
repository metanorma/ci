# frozen_string_literal: true

# Render the same sample documents with both HTML engines (ci#507, Step 13).
#
#   ruby html_parity_render.rb BASE_FLAVOR SAMPLES_DIR OUT_DIR [MAX_DOCS]
#
# Picks up to MAX_DOCS (default 3) source files from SAMPLES_DIR/metanorma.yml,
# evenly spread over the list, compiles each to presentation XML (tastes are
# resolved by the compile step) and renders that XML with the isodoc engine and
# with the document engine of BASE_FLAVOR. Writes HTML under
# OUT_DIR/{isodoc,document}/<n>.html
# and OUT_DIR/documents.txt (the source files compared). Exits non-zero when
# nothing could be compared; a document that fails to render is listed in
# OUT_DIR/failed.txt and fails the run too, so it cannot be skipped silently.
require "fileutils"
require "yaml"
require "nokogiri"
require "metanorma"
require "metanorma-core"

flavor, samples, out, max = ARGV
max = (max || 3).to_i
samples = File.expand_path(samples)
out = File.expand_path(out)
manifest = YAML.load_file(File.join(samples, "metanorma.yml"))
files = manifest.dig("metanorma", "source", "files") || []
files = files.select do |f|
  f.end_with?(".adoc") && File.file?(File.join(samples, f))
end
abort "no .adoc sources listed in metanorma.yml" if files.empty?
picked = if files.size <= max
           files
         else
           (0...max).map do |i|
             files[(i * (files.size - 1) / [max - 1, 1].max)]
           end.uniq
         end

FileUtils.mkdir_p(%w[isodoc document].map { |e| File.join(out, e) })
failed = []
compared = []
engines = %i[isodoc document]
picked.each_with_index do |rel, idx|
  Dir.chdir(samples) do
    Metanorma::Compile.new.compile(rel, agree_to_terms: true,
                                        no_install_fonts: true,
                                        extension_keys: [:presentation])
  end
  presxml = File.join(samples, rel.sub(/\.adoc\z/, ".presentation.xml"))
  abort "no presentation XML for #{rel}" unless File.file?(presxml)
  content = File.read(presxml)
  doc = Nokogiri::XML(content)
  bibdata = "//*[local-name()='bibdata']"
  lang = doc.at_xpath("#{bibdata}/*[local-name()='language']")&.text || "en"
  script = doc.at_xpath("#{bibdata}/*[local-name()='script']")&.text || "Latn"
  engines.each do |engine|
    target = File.join(out, engine.to_s, "#{idx}.html")
    Metanorma::Core::Isodoc.create(flavor.to_sym, lang: lang, script: script,
                                                  presxml: false,
                                                  html_engine: engine)
      .convert(presxml, content, false, target)
    raise "#{engine} produced no HTML" unless File.size?(target)
  end
  compared << rel
rescue StandardError, SystemExit, LoadError => e
  failed << "#{rel}: #{e.class}: #{e.message.lines.first&.strip}"
end
File.write(File.join(out, "documents.txt"), "#{compared.join("\n")}\n")
unless failed.empty?
  File.write(File.join(out, "failed.txt"),
             "#{failed.join("\n")}\n")
end
warn "compared #{compared.size}, failed #{failed.size}"
failed.each { |f| warn "FAILED #{f}" }
exit(compared.empty? || failed.any? ? 1 : 0)
