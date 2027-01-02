#!make
SRC := $(wildcard models/*.lml)

SVG := $(patsubst models/%.lml,images/%.svg,$(SRC))

all: $(SVG) verify-images

images/%.svg: models/%.lml
	lutaml-diagram generate $< --layout elk -o $@ -t svg

# Defensive content-type check (the ci#302/#303 gate, restated for SVG).
# The retired lutaml-lml PNG renderer silently wrote Graphviz dot source
# into .png output paths while `make all` still exited 0 (ci#303 — text
# content in files named *.png), and truncated renderer output has the
# same pass-silently risk. Every generated diagram must parse as SVG —
# root element svg, positive size, at least one node — so malformed
# output fails the build loudly. Ruby + stdlib REXML behaves identically
# on every CI OS, so the file(1)-based Windows skip is retired with the
# PNG renderer.
verify-images: $(SVG)
	ruby -rrexml/document -e 'bad=0;count=0;Dir.glob(ARGV).sort.each{|p|begin;root=REXML::Document.new(File.read(p)).root;w=root.attributes["width"].to_f;h=root.attributes["height"].to_f;ok=root.name=="svg"&&w>0&&h>0&&!root.get_elements("//rect").empty?;rescue StandardError;ok=false;end;unless ok;warn "ERROR: #{p} is not a valid SVG";bad+=1;end;count+=1};exit 1 if bad>0;warn "verify: #{count} SVG file(s) OK"' $(SVG)

clean:
	rm -f images/*.svg

.PHONY: clean verify-images all
