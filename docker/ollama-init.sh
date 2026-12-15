#!/usr/bin/env bash
# Runs on every start of the stack (DESIGN 12.1): downloads the pinned model if it is missing and
# checks its digest against the pinned one. A different digest stops the stack with exit code 1.
# The image has no curl, so the digest is read from /api/tags with bash's own /dev/tcp.
set -euo pipefail

model="${LLM_MODEL:-gemma3:4b-it-q4_K_M}"
expected="${LLM_DIGEST:-68ceab7e468a31c988b44d5a4984a0e21f58c4f7158c6ce29c1804babac38df7}"
read_timeout="${OLLAMA_INIT_READ_TIMEOUT_S:-10}"
export OLLAMA_HOST="${OLLAMA_HOST:-http://ollama:11434}"

fail() {
  echo "Hiba: $*" >&2
  exit 1
}

# The same rule as the api's settings: a value the api refuses must not get past this check.
[[ "$expected" =~ ^[0-9a-f]{64}$ ]] \
  || fail "az LLM_DIGEST 64 kisbetűs hexadecimális jegy legyen, „sha256:” előtag nélkül"
[[ "$read_timeout" =~ ^[1-9][0-9]*$ ]] \
  || fail "az OLLAMA_INIT_READ_TIMEOUT_S pozitív egész szám legyen"

# Prints the digest of $model as /api/tags lists it; prints nothing if the model is not listed.
installed_digest() {
  local address="${OLLAMA_HOST#http://}" host port response entry line started=$SECONDS
  address="${address%%/*}"
  host="${address%%:*}"
  port="${address##*:}"
  [[ "$port" != "$address" ]] || port=11434
  exec 3<>"/dev/tcp/${host}/${port}" || fail "az Ollama nem érhető el: ${host}:${port}"
  printf 'GET /api/tags HTTP/1.0\r\nHost: %s\r\n\r\n' "$host" >&3
  # Read with a time limit: an Ollama that never ends its answer must not hang the start.
  response=""
  while true; do
    if IFS= read -r -t "$read_timeout" line <&3; then
      response+="${line}"$'\n'
    else
      (($? <= 128)) || fail "az Ollama nem válaszolt időben (${read_timeout} mp)"
      response+="${line}"
      break
    fi
    ((SECONDS - started <= read_timeout)) || fail "az Ollama nem válaszolt időben (${read_timeout} mp)"
  done
  exec 3<&-
  [[ "$response" == "HTTP/1."*" 200 "* ]] || fail "az Ollama modell-listája nem olvasható"
  entry="${response#*\"name\":\"${model}\"}"
  [[ "$entry" != "$response" ]] || return 0
  entry="${entry%%\}*}"
  if [[ "$entry" =~ \"digest\":\"(sha256:)?([0-9a-f]{64})\" ]]; then
    echo "${BASH_REMATCH[2]}"
  else
    fail "a(z) ${model} digestje nem olvasható az Ollama válaszából"
  fi
}

actual="$(installed_digest)"
if [[ -z "$actual" ]]; then
  echo "A(z) ${model} modell letöltése..."
  ollama pull "$model" || fail "a(z) ${model} letöltése nem sikerült"
  actual="$(installed_digest)"
  [[ -n "$actual" ]] || fail "a(z) ${model} a letöltés után sincs a modell-listában"
fi

if [[ "$actual" != "$expected" ]]; then
  fail "a(z) ${model} digestje eltér: várt ${expected}, kapott ${actual}"
fi
echo "A(z) ${model} modell digestje egyezik: ${actual}"
