#!/usr/bin/env bash
# Manual spike for ADR 004: egress and port publishing of a container that must expose
# a port on 127.0.0.1 but must not reach the internet (webui, INV-2).
# Not part of the gates. Run from Git Bash with Docker Desktop started. IPv4 only.
# host.docker.internal is NOT measured.
set -u
export MSYS_NO_PATHCONV=1

# busybox:1.37 (index digest), resolved with: docker buildx imagetools inspect busybox:1.37
IMAGE='busybox:1.37@sha256:a7dbc319b1438115a207e11930dc4bb3e643dcb3ec0bdd694bb36cd8fad289ec'
P="llw-spike-egress-$$"
HOST_PORT=38080

cleanup() {
  local c n
  for c in $(docker ps -aq --filter "name=$P"); do docker rm -f "$c" >/dev/null 2>&1; done
  for n in $(docker network ls -q --filter "name=$P"); do docker network rm "$n" >/dev/null 2>&1; done
}
trap cleanup EXIT

probe() { # container, kind -> RAGGIUNTO | BLOCCATO | ERRORE
  local c="$1" rc running
  running="$(docker inspect -f '{{.State.Running}}' "$c" 2>/dev/null)"
  if [ "$running" != true ]; then echo ERRORE; return; fi
  case "$2" in
    tcp) docker exec "$c" timeout 8 nc -w 5 1.1.1.1 80 </dev/null >/dev/null 2>&1 ;;
    dns) docker exec "$c" timeout 10 nslookup example.com >/dev/null 2>&1 ;;
    http) docker exec "$c" timeout 10 wget -q -T 5 -O /dev/null http://example.com/ >/dev/null 2>&1 ;;
  esac
  rc=$?
  # 125/126/127: docker exec or the command could not run (not a network result).
  # 124/143: busybox timeout fired, the destination was not reached.
  case "$rc" in
    0) echo RAGGIUNTO ;;
    125 | 126 | 127) echo ERRORE ;;
    *) echo BLOCCATO ;;
  esac
}

declare -A TCP DNS HTTP HOSTPORT DPORT
measure() { # scenario, container, with_port(0/1)
  local s="$1" c="$2"
  TCP[$s]="$(probe "$c" tcp)"
  DNS[$s]="$(probe "$c" dns)"
  HTTP[$s]="$(probe "$c" http)"
  if [ "$3" = 1 ]; then
    local code
    code="$(curl -s -m 5 -o /dev/null -w '%{http_code}' "http://127.0.0.1:$HOST_PORT/" 2>/dev/null)"
    if [ "$code" != "000" ] && [ -n "$code" ]; then HOSTPORT[$s]="RAGGIUNTO ($code)"; else HOSTPORT[$s]=BLOCCATO; fi
    DPORT[$s]="$(docker port "$c" 2>/dev/null | awk '{print $NF}' | sort -u | tr '\n' ' ')"
  else
    HOSTPORT[$s]="-"
    DPORT[$s]="-"
  fi
}

# S-ctrl: default bridge network (positive control)
docker run -d --name "$P-ctrl" "$IMAGE" sleep 600 >/dev/null 2>&1
measure S-ctrl "$P-ctrl" 0
if [ "${TCP[S-ctrl]}" != RAGGIUNTO ] || [ "${DNS[S-ctrl]}" != RAGGIUNTO ] || [ "${HTTP[S-ctrl]}" != RAGGIUNTO ]; then
  echo "S-ctrl cannot reach the internet: results not valid" >&2
  exit 2
fi

# S1: internal network only
docker network create --internal "$P-int1" >/dev/null 2>&1
docker run -d --name "$P-s1" --network "$P-int1" "$IMAGE" sleep 600 >/dev/null 2>&1
measure S1 "$P-s1" 0

# run_dual: create on edge, connect internal, start. Args: name, edge, internal, extra docker args
FAILED=0
run_dual() {
  local name="$1" edge="$2" int="$3"
  shift 3
  docker create --name "$name" --network "$edge" "$@" >/dev/null 2>&1 || return 1
  docker network connect "$int" "$name" >/dev/null 2>&1 || return 1
  docker start "$name" >/dev/null 2>&1 || return 1
}

# S2: internal + normal edge
docker network create --internal "$P-int2" >/dev/null 2>&1
docker network create "$P-edge2" >/dev/null 2>&1
run_dual "$P-s2" "$P-edge2" "$P-int2" "$IMAGE" sleep 600 || { echo "run_dual failed: s2" >&2; FAILED=1; }
measure S2 "$P-s2" 0

# S3: as S2, with published port on 127.0.0.1
docker network create --internal "$P-int3" >/dev/null 2>&1
docker network create "$P-edge3" >/dev/null 2>&1
run_dual "$P-s3" "$P-edge3" "$P-int3" -p "127.0.0.1:$HOST_PORT:8080" "$IMAGE" httpd -f -p 8080 || { echo "run_dual failed: s3" >&2; FAILED=1; }
sleep 2
measure S3 "$P-s3" 1
docker rm -f "$P-s3" >/dev/null 2>&1

# S4: as S3, edge without IP masquerade
docker network create --internal "$P-int4" >/dev/null 2>&1
docker network create -o com.docker.network.bridge.enable_ip_masquerade=false "$P-edge4" >/dev/null 2>&1
run_dual "$P-s4" "$P-edge4" "$P-int4" -p "127.0.0.1:$HOST_PORT:8080" "$IMAGE" httpd -f -p 8080 || { echo "run_dual failed: s4" >&2; FAILED=1; }
sleep 2
measure S4 "$P-s4" 1
docker rm -f "$P-s4" >/dev/null 2>&1

# S5: gateway_mode_ipv4=isolated on a non-internal edge (documented as usable only with --internal)
S5NOTE="creazione della rete edge riuscita"
if docker network create -o com.docker.network.bridge.gateway_mode_ipv4=isolated "$P-edge5" >/dev/null 2>&1; then
  docker network create --internal "$P-int5" >/dev/null 2>&1
  run_dual "$P-s5" "$P-edge5" "$P-int5" -p "127.0.0.1:$HOST_PORT:8080" "$IMAGE" httpd -f -p 8080 || { echo "run_dual failed: s5" >&2; FAILED=1; }
  sleep 2
  measure S5 "$P-s5" 1
  docker rm -f "$P-s5" >/dev/null 2>&1
else
  S5NOTE="rete edge con gateway_mode_ipv4=isolated non creabile senza --internal"
  TCP[S5]=n/d; DNS[S5]=n/d; HTTP[S5]=n/d; HOSTPORT[S5]=n/d; DPORT[S5]=n/d
fi

# S0: internal only, with -p
docker network create --internal "$P-int0" >/dev/null 2>&1
if docker run -d --name "$P-s0" --network "$P-int0" -p "127.0.0.1:$HOST_PORT:8080" "$IMAGE" httpd -f -p 8080 >/dev/null 2>&1; then
  sleep 2
  measure S0 "$P-s0" 1
else
  TCP[S0]=n/d; DNS[S0]=n/d; HTTP[S0]=n/d; HOSTPORT[S0]="BLOCCATO (container non avviato)"; DPORT[S0]=-
fi

echo "Docker engine: $(docker version --format '{{.Server.Version}}') | compose: $(docker compose version --short) | piattaforma: $(docker version --format '{{.Server.Platform.Name}}') | data: $(date +%F)"
echo
echo "| Scenario | TCP 1.1.1.1:80 | DNS esterno | HTTP per nome | Porta da host (127.0.0.1:$HOST_PORT) | docker port |"
echo "|---|---|---|---|---|---|"
for s in S-ctrl S0 S1 S2 S3 S4 S5; do
  echo "| $s | ${TCP[$s]} | ${DNS[$s]} | ${HTTP[$s]} | ${HOSTPORT[$s]} | ${DPORT[$s]} |"
done
echo
echo "S5: $S5NOTE"
if [ "$FAILED" -ne 0 ]; then
  echo "misura incompleta: almeno un container non e stato creato" >&2
  exit 3
fi
# Any ERRORE cell means the measurement is not valid: exit non-zero (never report it as a pass).
for cell in "${TCP[@]}" "${DNS[@]}" "${HTTP[@]}" "${HOSTPORT[@]}"; do
  case "$cell" in
    ERRORE*)
      echo "misura non valida: almeno una cella e ERRORE" >&2
      exit 4
      ;;
  esac
done
exit 0
