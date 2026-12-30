#!/usr/bin/env bash
# Disposable GitHub-hosted runner only. Installer uses fixed names; never run against a developer's Docker daemon.
set -Eeuo pipefail
umask 077
[[ ${GITHUB_EVENT_NAME:-} == pull_request && ${GITHUB_REF:-} == refs/pull/89/merge ]]
[[ ${GITHUB_REPOSITORY:-} == tosumitdhaka/trishul-snmp-suite && ${GITHUB_HEAD_REF:-} == fix/ui-audit-v2.5.3 ]]
[[ ${RUNNER_ENVIRONMENT:-} == github-hosted && ${CANDIDATE:-} =~ ^[0-9a-f]{40}$ ]]
[[ $(git rev-parse HEAD) == "$CANDIDATE" && -z $(git status --porcelain) && ! -e .env ]]
printf 'Candidate %s, tree %s\n' "$CANDIDATE" "$(git rev-parse 'HEAD^{tree}')"
image="suite-pr89-candidate:$CANDIDATE"
registry="127.0.0.1:5000/suite-pr89:$CANDIDATE"
app=trishul-snmp-suite
legacy=trishul-snmp-data
target=trishul-snmp-suite-data
log="$RUNNER_TEMP/suite-pr89-installer.log"
backup="$RUNNER_TEMP/suite-pr89-backup"
mkdir -m 700 "$backup"
# Fail before arming cleanup if the Docker host isn't pristine.
for name in "$app" trishul-snmp-backend trishul-snmp-frontend pr89-registry; do
  if docker container inspect "$name" >/dev/null 2>&1; then echo "Container already exists: $name"; exit 1; fi
done
for vol in "$legacy" "$target"; do
  if docker volume inspect "$vol" >/dev/null 2>&1; then echo "Volume already exists: $vol"; exit 1; fi
done
# Installer publishes ports for real installations. On this throwaway host,
# disallow new inbound connections on those ports from the external interface
# (both forwarded Docker traffic and any host-side userland proxy).
uplink=$(ip -4 route show default | awk 'NR==1 {print $5}')
[[ -n $uplink ]]
for fw in iptables ip6tables; do
  for rule in 'tcp 8980,5000' 'udp 1061,1162'; do
    read -r proto ports <<< "$rule"
    sudo "$fw" -I INPUT 1 -i "$uplink" -p "$proto" -m multiport --dports "$ports" -j DROP
  done
  sudo "$fw" -I FORWARD 1 -i "$uplink" -m conntrack --ctstate NEW -j DROP
done
cleanup() {
  rc=$?
  trap - EXIT
  set +e
  if (( rc != 0 )); then
    # Don't dump environment, HTTP headers, app logs, DBs or volume files.
    docker inspect -f 'candidate state={{.State.Status}} exit={{.State.ExitCode}}' "$app" 2>/dev/null
  fi
  docker rm -fv "$app" pr89-registry >/dev/null 2>&1
  for vol in "$legacy" "$target"; do
    if docker volume inspect "$vol" >/dev/null 2>&1; then docker volume rm "$vol" >/dev/null || rc=1; fi
  done
  if docker inspect "$app" >/dev/null 2>&1 || docker inspect pr89-registry >/dev/null 2>&1; then rc=1; fi
  echo "Disposable container/volume cleanup checked."
  exit "$rc"
}
trap cleanup EXIT
install_candidate() {
  : >"$log"
  if ! bash install-trishul-snmp-suite.sh "$@" >"$log" 2>&1; then
    # Bounded Docker/installer errors only. Never expose full install output.
    grep -Ei '^ERROR:|^Error response from daemon:|^docker: |timed out$|failed to solve:' "$log" | tail -n 8 || true
    echo "Installer command failed: $1"; return 1
  fi
}
version() {
  python - <<'PY'
import json, urllib.request
for path in ("/api/meta", "/api/health"):
    with urllib.request.urlopen("http://127.0.0.1:8980"+path, timeout=10) as r:
        data = json.load(r)
        assert r.status == 200 and data["version"] == "2.5.3"
        if path.endswith("health"):
            assert data["status"] == "ok"
PY
}
volume_sh() {
  docker run --rm --network none --user 0 --entrypoint sh -v "$1:/probe:$2" "$image" -ecu "$3"
}
snapshot() {
  docker run --rm --network none --user 0 --entrypoint tar -v "$1:/probe:ro" "$image" -C /probe -cf - . > "$backup/$2.tar"
  tar -tf "$backup/$2.tar" >/dev/null
}
check_runtime() {
  [[ $(docker inspect -f '{{.Image}}' "$app") == "$candidate_id" ]]
  version
}
# Prove clean source build via the user entry point, not just 'docker build'.
echo 'Installer: up-local from exact candidate'
install_candidate up-local --image "$image"
candidate_id=$(docker image inspect -f '{{.Id}}' "$image")
check_runtime
echo "PASS up-local (running candidate $candidate_id)"
# A UI failure must fail the job. Still exercise the independent pull and
# migration gates on fresh volumes, so they can report their own results.
browser_status=0
python scripts/pr89_browser_smoke.py || browser_status=$?
docker rm -f "$app" >/dev/null
snapshot "$target" local-install
docker volume rm "$target" >/dev/null
# Publish only to a private throwaway loopback registry (no credentials,
# package registry, GitHub Release, tag, or externally reachable registry).
docker run -d --name pr89-registry -p 127.0.0.1:5000:5000 registry:2 >/dev/null
for n in {1..30}; do curl -fsS http://127.0.0.1:5000/v2/ >/dev/null 2>&1 && break; sleep 1; done
curl -fsS http://127.0.0.1:5000/v2/ >/dev/null
docker tag "$image" "$registry"
docker push "$registry" >/dev/null
docker image rm "$registry" >/dev/null
if docker image inspect "$registry" >/dev/null 2>&1; then echo 'Pull alias unexpectedly cached'; exit 1; fi
echo 'Installer: clean up with a local registry image override'
install_candidate up --image "$registry"
[[ $(docker inspect -f '{{.Config.Image}}' "$app") == "$registry" ]]
check_runtime
echo 'PASS clean registry pull, first-use volume and matching live image'
docker rm -f "$app" >/dev/null
snapshot "$target" clean-install
docker volume rm "$target" >/dev/null
docker volume create "$legacy" >/dev/null
volume_sh "$legacy" rw 'mkdir -p /probe/fixture-v1/nested; printf original >/probe/fixture-v1/nested/sample; printf hidden >/probe/fixture-v1/.state'
snapshot "$legacy" legacy-before
legacy_unchanged() {
  # tar --compare checks content, ownership, permissions and modification times.
  docker run --rm -i --network none --user 0 --entrypoint tar -v "$legacy:/probe:ro" "$image" -C /probe -df - < "$backup/legacy-before.tar"
  [[ $(volume_sh "$legacy" ro 'find /probe -mindepth 1 | wc -l') == 4 ]]
}
echo 'Installer: legacy copy into empty target'
install_candidate up --image "$registry"
check_runtime
legacy_unchanged
volume_sh "$target" ro 'test "$(cat /probe/fixture-v1/nested/sample)" = original; test "$(cat /probe/fixture-v1/.state)" = hidden; test "$(stat -c %u:%g /probe/fixture-v1/.state)" = 10001:10001'
echo 'PASS original volume unchanged and both nested/hidden fixtures copied'
docker rm -f "$app" >/dev/null
# Independent target changes must not be replaced or merged on the second up.
volume_sh "$target" rw 'printf changed >/probe/fixture-v1/nested/sample; rm /probe/fixture-v1/.state; printf target-only >/probe/unique-target'
snapshot "$target" nonempty-before
install_candidate up --image "$registry"
check_runtime
legacy_unchanged
volume_sh "$target" ro 'test "$(cat /probe/fixture-v1/nested/sample)" = changed; test "$(cat /probe/unique-target)" = target-only; test ! -e /probe/fixture-v1/.state'
echo 'PASS nonempty target preserved; legacy was not merged or modified'
[[ -z $(git status --porcelain) ]]
exit "$browser_status"
