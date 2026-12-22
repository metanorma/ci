#!/usr/bin/env bash
# html_parity_run.sh FLAVOR WORK_DIR: old (isodoc) against new (document) HTML.
# Both sides read the same presentation XML, built by the new gems.
# Old side: each flavor's own converter, from the gems pinned in
# html_parity_locks/. New side: metanorma and relaton main, newest flavor gems.
set -u
F="$1"
S="$(cd "$(dirname "$0")" && pwd)"
mkdir -p "$2"
W="$(cd "$2" && pwd)"
mkdir -p "$W/old" "$W/new"

result() { echo "RESULT $F $*" | tee "$W/result.txt"; }
fail() {
  result "error $1"
  [ -n "${2:-}" ] && tail -40 "$2"
  exit 1
}
cfg() {
  python3 -I -c 'import json,sys
v = json.load(open(sys.argv[1]))["flavors"][sys.argv[2]].get(sys.argv[3], "")
print(" ".join(v) if isinstance(v, list) else v)' "$S/html_parity_flavors.json" "$F" "$1"
}

REPO=$(cfg samples) REF=$(cfg samples_ref) BASE=$(cfg base) GEMS=$(cfg gems)
# gems a flavor needs today that its pinned old side did not
NEW_GEMS=$(cfg new_gems)
# fetch only the pinned commit: some samples repos have very large histories
rm -rf "${W:?}/samples"
git init -q "$W/samples" || fail samples
(cd "$W/samples" && git fetch -q --depth 1 "https://github.com/$REPO.git" "$REF" &&
  git checkout -q FETCH_HEAD) || fail samples
# mn-samples-swf commits gitlinks without a .gitmodules
if [ -f "$W/samples/.gitmodules" ]; then
  (cd "$W/samples" && git submodule update -q --init --recursive --depth 1) || fail samples
fi

{
  echo 'source "https://rubygems.org"'
  echo 'gem "metanorma", git: "https://github.com/metanorma/metanorma"'
  echo 'gem "relaton", git: "https://github.com/relaton/relaton"'
  for g in $GEMS $NEW_GEMS; do echo "gem \"$g\""; done
  # mml 2.4.16 calls a method released lutaml-model (0.8.219) lacks
  echo 'gem "mml", "2.4.15"'
  # plurimath 0.12.23 fails to parse formulas
  echo 'gem "plurimath", "0.12.22"'
  # leptris 1.10.8.4 shipped no arm64-darwin build
  if [ "$(uname -sm)" = "Darwin arm64" ]; then echo 'gem "leptris", "1.10.8.3"'; fi
} > "$W/new/Gemfile"
# resolve afresh: the new side is always the newest code
rm -f "$W/new/Gemfile.lock" "$W/list.tsv"
BUNDLE_GEMFILE="$W/new/Gemfile" bundle install -j4 > "$W/new/install.log" 2>&1 || fail new-install "$W/new/install.log"

python3 -I -c 'import json,sys
c = json.load(open(sys.argv[1]))
print("source \"https://rubygems.org\"")
gems = dict(c["core_gems"]); gems.update({g: None for g in c["flavors"][sys.argv[2]]["gems"]})
for name, ver in gems.items():
    print(f"gem \"{name}\"" + (f", \"{ver}\"" if ver else ""))' "$S/html_parity_flavors.json" "$F" > "$W/old/Gemfile"
LOCK="$S/html_parity_locks/$F.Gemfile.lock"
[ -f "$LOCK" ] || fail no-old-lock
cp "$LOCK" "$W/old/Gemfile.lock"
BUNDLE_GEMFILE="$W/old/Gemfile" BUNDLE_FROZEN=true bundle install -j4 > "$W/old/install.log" 2>&1 || fail old-install "$W/old/install.log"

rm -rf "${W:?}/isodoc" "${W:?}/document" "${W:?}/signoff"
BUNDLE_GEMFILE="$W/new/Gemfile" bundle exec ruby "$S/html_parity_render.rb" xml "$W/samples" "$W/list.tsv" > "$W/xml.log" 2>&1
grep -q "xml" "$W/list.tsv" 2>/dev/null || fail xml "$W/xml.log"
BUNDLE_GEMFILE="$W/new/Gemfile" bundle exec ruby "$S/html_parity_render.rb" html "$BASE" "$W/samples" "$W/list.tsv" document "$W/document" > "$W/new.log" 2>&1
BUNDLE_GEMFILE="$W/old/Gemfile" bundle exec ruby "$S/html_parity_render.rb" html "$BASE" "$W/samples" "$W/list.tsv" isodoc "$W/isodoc" > "$W/old.log" 2>&1

python3 -B "$S/html_parity_summary.py" "$F" "$W" | tee "$W/result.txt"
exit "${PIPESTATUS[0]}"
