#!/bin/zsh
set -eu
cd "${0:A:h}"

app_url="http://127.0.0.1:8000"
install_dir="$HOME/Library/Application Support/Kindle Language"
job_label="codex.kindle.language"

mkdir -p "$install_dir"
cp app.py index.html "$install_dir/"
if [[ -f data/learning.db && ! -f "$install_dir/data/learning.db" ]]; then
  mkdir -p "$install_dir/data"
  cp data/learning.db "$install_dir/data/learning.db"
fi

launchctl remove "$job_label" 2>/dev/null || true
for attempt in {1..40}; do
  if ! curl --silent --fail --max-time 1 "$app_url/api/state" >/dev/null; then
    break
  fi
  sleep 0.25
done
launchctl submit -l "$job_label" -o "$install_dir/server.log" -e "$install_dir/server-error.log" -- /usr/bin/python3 "$install_dir/app.py"

for attempt in {1..40}; do
  if curl --silent --fail --max-time 1 "$app_url/api/state" >/dev/null; then
    open "$app_url"
    print "Kindle Language is ready. You can close this window."
    exit 0
  fi
  sleep 0.25
done

print "The app did not start. Error details:"
cat "$install_dir/server-error.log"
exit 1
