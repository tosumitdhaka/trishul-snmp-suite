#!/usr/bin/env bash
# Run only after tag validation, reusable CI and the local multi-architecture build.
set -euo pipefail
image="${IMAGE,,}"
archive="oci-archive:$RUNNER_TEMP/suite.tar"
python3 scripts/check_release_tag.py
test "$GITHUB_REF_NAME" = "v$VERSION"
test "$image" = "ghcr.io/${GITHUB_REPOSITORY,,}"

# Do not overwrite a previously published version, including an orphan left
# after an interrupted publish. Failure to list the existing package is fatal.
skopeo list-tags "docker://$image" | python3 -c '
import json, re, sys
def stable(s):
    m = re.fullmatch(r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)", s)
    return tuple(map(int, m.groups())) if m else None
candidate = stable(sys.argv[1])
if not candidate or any(stable(t) and stable(t) >= candidate for t in json.load(sys.stdin)["Tags"]):
    sys.exit("GHCR already contains an equal or newer stable version")
' "$VERSION"

# Verify the local index before the first registry write. BuildKit may include
# additional attestation descriptors (unknown/unknown).
skopeo inspect --raw "$archive" | python3 -c '
import json, sys
platforms = {(p.get("os"), p.get("architecture"))
             for m in json.load(sys.stdin)["manifests"] if (p := m.get("platform"))}
if not {("linux", "amd64"), ("linux", "arm64")} <= platforms:
    sys.exit("missing required platforms in the candidate index")
'
digestfile="$RUNNER_TEMP/suite.digest"
skopeo copy --all --preserve-digests --digestfile "$digestfile" "$archive" "docker://$image:$VERSION"
digest="$(cat "$digestfile")"
[[ "$digest" =~ ^sha256:[0-9a-f]{64}$ ]]
python3 scripts/check_release_tag.py
skopeo copy --all --preserve-digests "docker://$image@$digest" "docker://$image:latest"
for alias in "$VERSION" latest; do
    observed="$(skopeo inspect --raw "docker://$image:$alias" | skopeo manifest-digest /dev/stdin)"
    test "$observed" = "$digest"
done
