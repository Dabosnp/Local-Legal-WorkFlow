#!/usr/bin/env bash
# Manual spike for ADR 002: how a provider key can be handed to one container.
# Not part of the gates. Uses only a dummy value in a temporary folder: the repository
# .env is never loaded (--project-directory and --env-file point to the temp folder).
# The value is never printed. Run from Git Bash with Docker Desktop started.
set -u
export MSYS_NO_PATHCONV=1

# busybox:1.37 (index digest), resolved with: docker buildx imagetools inspect busybox:1.37
IMAGE='busybox:1.37@sha256:a7dbc319b1438115a207e11930dc4bb3e643dcb3ec0bdd694bb36cd8fad289ec'
PROJECT='llw-spike-secrets'
VALUE="dummy-not-a-key-$$"

tmp="$(mktemp -d)" || {
  echo "mktemp failed: results not valid" >&2
  exit 2
}
[ -n "$tmp" ] && [ -d "$tmp" ] || exit 2
tmpw="$(cygpath -m "$tmp" 2>/dev/null || echo "$tmp")" # path form understood by docker.exe
cleanup() {
  docker compose -p "$PROJECT" --project-directory "$tmpw" -f "$tmpw/compose.yml" \
    --env-file "$tmpw/spike.env" down -v --remove-orphans >/dev/null 2>&1
  rm -rf "$tmp"
}
trap cleanup EXIT

printf '%s' "$VALUE" >"$tmp/spike_key" # no BOM, no trailing newline
printf 'SPIKE_KEY=%s\n' "$VALUE" >"$tmp/spike.env"

cat >"$tmp/compose.yml" <<EOF
name: $PROJECT
services:
  a:
    image: $IMAGE
    secrets: [spike_key_a]
    entrypoint:
      - sh
      - -c
      - 'export SPIKE_KEY="\$\$(cat /run/secrets/spike_key_a)"; exec sleep 3600'
  b:
    image: $IMAGE
    secrets: [spike_key_b]
    entrypoint:
      - sh
      - -c
      - 'export SPIKE_KEY="\$\$(cat /run/secrets/spike_key_b)"; exec sleep 3600'
  c:
    image: $IMAGE
    environment:
      SPIKE_KEY: \${SPIKE_KEY}
    entrypoint: ["sleep", "3600"]
secrets:
  spike_key_a:
    file: $tmpw/spike_key
  spike_key_b:
    environment: SPIKE_KEY
EOF

dc() {
  docker compose -p "$PROJECT" --project-directory "$tmpw" -f "$tmpw/compose.yml" \
    --env-file "$tmpw/spike.env" "$@"
}

# Variant B reads the secret from the environment of the compose process.
export SPIKE_KEY="$VALUE"
if ! dc up -d >/dev/null 2>&1; then
  echo "up failed: results not valid" >&2
  exit 2
fi
sleep 2

yn() { if [ "$1" -gt 0 ] 2>/dev/null; then echo SI; else echo NO; fi; }

sees_var() { # service -> SI | NO | ERRORE
  local cid out rc
  cid="$(dc ps -q "$1")"
  [ -n "$cid" ] || { echo ERRORE; return; }
  out="$(docker exec "$cid" sh -c "tr '\0' '\n' </proc/1/environ | grep -c '^SPIKE_KEY=$VALUE\$'" 2>/dev/null)"
  rc=$?
  # grep -c exits 1 when the count is 0; 2 or more means the command could not run.
  if [ "$rc" -ge 2 ]; then echo ERRORE; else yn "$out"; fi
}
in_inspect() { # service -> SI | NO | ERRORE
  local cid env
  cid="$(dc ps -q "$1")"
  [ -n "$cid" ] || { echo ERRORE; return; }
  env="$(docker inspect -f '{{json .Config.Env}}' "$cid" 2>/dev/null)" || { echo ERRORE; return; }
  yn "$(printf '%s\n' "$env" | grep -c -F "$VALUE")"
}
config_block() { # service: rendered `compose config` block of one service
  dc config 2>/dev/null | awk -v svc="  $1:" '
    $0 == svc {on=1; next} on && /^  [a-z]/ {on=0} on {print}'
}
in_config() { # service -> SI | NO | ERRORE
  local block
  block="$(config_block "$1")"
  [ -n "$block" ] || { echo ERRORE; return; }
  yn "$(printf '%s\n' "$block" | grep -c -F "$VALUE")"
}

declare -A SEES INSPECT CONFIG RESTART
for s in a b c; do
  SEES[$s]="$(sees_var "$s")"
  INSPECT[$s]="$(in_inspect "$s")"
  CONFIG[$s]="$(in_config "$s")"
done
secrets_leak() { # -> SI | NO | ERRORE (ERRORE if `compose config` fails or is empty)
  local cfg
  cfg="$(dc config 2>/dev/null)" || { echo ERRORE; return; }
  [ -n "$cfg" ] || { echo ERRORE; return; }
  yn "$(printf '%s
' "$cfg" | awk '/^secrets:/{on=1} on' | grep -c -F "$VALUE")"
}
SECRETS_LEAK="$(secrets_leak)"
for s in a b c; do
  docker restart "$(dc ps -q "$s")" >/dev/null 2>&1
  sleep 2
  RESTART[$s]="$(sees_var "$s")"
done
unset SPIKE_KEY

echo "Docker engine: $(docker version --format '{{.Server.Version}}'), compose: $(docker compose version --short), date: $(date +%F)"
echo
echo "| Variante | Il processo vede la variabile | Valore in docker inspect (.Config.Env) | Valore in compose config (servizio) | Variabile disponibile dopo docker restart |"
echo "|---|---|---|---|---|"
echo "| A: secret file + entrypoint | ${SEES[a]} | ${INSPECT[a]} | ${CONFIG[a]} | ${RESTART[a]} |"
echo "| B: secret da environment + entrypoint | ${SEES[b]} | ${INSPECT[b]} | ${CONFIG[b]} | ${RESTART[b]} |"
echo "| C: interpolazione environment | ${SEES[c]} | ${INSPECT[c]} | ${CONFIG[c]} | ${RESTART[c]} |"
echo
echo "Valore nella sezione secrets di compose config: $SECRETS_LEAK"
# Any ERRORE cell means the measurement is not valid: exit non-zero (never report it as a pass).
for cell in "${SEES[@]}" "${INSPECT[@]}" "${CONFIG[@]}" "${RESTART[@]}" "$SECRETS_LEAK"; do
  if [ "$cell" = ERRORE ]; then
    echo "misura non valida: almeno una cella e ERRORE" >&2
    exit 4
  fi
done
exit 0
