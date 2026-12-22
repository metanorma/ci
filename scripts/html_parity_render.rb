# frozen_string_literal: true

# ruby render.rb xml SAMPLES_DIR LIST_OUT
# ruby render.rb html FLAVOR SAMPLES_DIR LIST ENGINE OUT_DIR
require "fileutils"
require "yaml"
require "nokogiri"
require "metanorma"
begin
  require "metanorma-core"
rescue LoadError
  require "metanorma/core"
end

# Every source a samples repo lists, collections expanded to their members.
# A listed file that is missing stays in the list, so it counts as a failure.
def sources(samples)
  root = File.join(samples, "metanorma.yml")
  unless File.file?(root)
    return Dir.glob("sources/**/document.adoc", base: samples).sort
  end

  files = YAML.load_file(root).dig("metanorma", "source", "files") || []
  files.flat_map { |f| expand(samples, f) }.uniq
end

def expand(samples, file)
  path = File.join(samples, file)
  return [file.sub(/\.xml\z/, ".adoc")] unless file.end_with?(".yml") && File.file?(path)

  filerefs(YAML.load_file(path, aliases: true, permitted_classes: [Date, Time]))
    .flat_map { |ref| expand(samples, File.join(File.dirname(file), ref)) }
end

def filerefs(node)
  case node
  when Hash then node.flat_map { |k, v| k == "fileref" ? [v] : filerefs(v) }
  when Array then node.flat_map { |v| filerefs(v) }
  else []
  end
end

mode = ARGV.shift
if mode == "xml"
  samples, list = ARGV.map { |a| File.expand_path(a) }
  done = []
  sources(samples).each_with_index do |rel, idx|
    xml = File.join(samples, rel.sub(/\.adoc\z/, ".presentation.xml"))
    FileUtils.rm_f(xml)
    Dir.chdir(samples) do
      Metanorma::Compile.new.compile(rel, agree_to_terms: true,
                                          no_install_fonts: true,
                                          extension_keys: [:presentation])
    end
    raise "no presentation XML" unless File.file?(xml)

    done << "#{idx}\t#{xml}"
    warn "XML ok #{rel}"
  rescue StandardError, SystemExit, LoadError => e
    warn "XML FAILED #{rel}: #{e.class}: #{e.message.lines.first&.strip}"
  end
  File.write(list, "#{done.join("\n")}\n")
else
  flavor, samples, list, engine, out = ARGV
  list = File.expand_path(list)
  out = File.expand_path(out)
  FileUtils.mkdir_p(out)
  shown = false
  File.readlines(list, chomp: true).reject(&:empty?).each do |line|
    idx, xml = line.split("\t", 2)
    content = File.read(xml)
    bib = "//*[local-name()='bibdata']"
    doc = Nokogiri::XML(content)
    lang = doc.at_xpath("#{bib}/*[local-name()='language']")&.text || "en"
    script = doc.at_xpath("#{bib}/*[local-name()='script']")&.text || "Latn"
    target = File.join(out, "#{idx}.html")
    Dir.chdir(File.dirname(xml)) do
      conv = Metanorma::Core::Isodoc.create(flavor.to_sym, lang: lang, script: script,
                                                           presxml: false,
                                                           html_engine: engine.to_sym)
      warn "CONVERTER #{engine}: #{conv.class}" unless shown
      shown = true
      conv.convert(xml, content, false, target)
    end
    raise "no HTML produced" unless File.size?(target)

    warn "#{engine} ok #{idx}"
  rescue StandardError, SystemExit, LoadError => e
    warn "#{engine} FAILED #{idx}: #{e.class}: #{e.message.lines.first&.strip}"
  end
end
