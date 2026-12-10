#!/bin/zsh
set -eu
cd "${0:A:h}"

app_url="http://127.0.0.1:8000"
if ! curl --silent --fail --max-time 1 "$app_url/api/state" >/dev/null; then
  /bin/zsh './Start Kindle Language.command'
fi

vocab_file=""
for candidate in "$HOME/Downloads/vocab.db" "$HOME/Desktop/vocab.db" "$PWD/vocab.db"; do
  if [[ -f "$candidate" ]]; then
    vocab_file="$candidate"
    break
  fi
done

if [[ -n "$vocab_file" ]]; then
  response=$(curl --silent --show-error --fail --max-time 30 --request POST --header 'Content-Type: application/octet-stream' --data-binary "@$vocab_file" "$app_url/api/import")
  print "Imported from $vocab_file"
  print -r -- "$response" | /usr/bin/python3 -c '
import json, sys
result = json.load(sys.stdin)
print("Added {added} new words and refreshed {updated} existing words.".format(**result))
'
  exit 0
fi

response=$(curl --silent --show-error --fail --max-time 30 --request POST "$app_url/api/sync")
print -r -- "$response" | /usr/bin/python3 -c '
import json, sys
result = json.load(sys.stdin)
if not result["found"]:
    print(result["message"])
elif not result["changed"]:
    print("Kindle found. Your words are already up to date.")
else:
    print("Synced {added} new words and refreshed {updated} existing words.".format(**result))
'
