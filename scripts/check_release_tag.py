"""Read-only release gate. Validate the Actions push, checkout, version and live tag.

No tag, release, image or repository state is created by this command.
"""
import json
import os
import re
import subprocess
import sys
from pathlib import Path

STABLE = re.compile(r"v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)")
SHA = re.compile(r"[a-f0-9]{40}")
ROOT = Path(__file__).resolve().parents[1]


def require(ok, message):
    if not ok:
        raise ValueError(message)


def number(tag):
    match = STABLE.fullmatch(tag)
    return tuple(map(int, match.groups())) if match else None


def check_markers(root, version):
    """Static reads only; do not source a dotenv file or import application code."""
    patterns = {
        ".env.example": (r"^APP_VERSION=(.*)$", 1),
        "backend/app/__init__.py": (r'^__version__ = "([^"]+)"$', 1),
        "backend/app/core/config.py": (r'os\.getenv\("APP_VERSION", "([^"]+)"\)', 1),
        "docker-compose.yml": (r"\$\{APP_VERSION:-([^}]+)\}", 2),
        "install-trishul-snmp-suite.sh": (r"read_env_default APP_VERSION ([^)]+)\)", 1),
    }
    for path, (pattern, count) in patterns.items():
        require(re.findall(pattern, (root / path).read_text(), re.M) == [version] * count,
                f"{path}: expected release version {version}")
    package = json.loads((root / "frontend/package.json").read_text())
    lock = json.loads((root / "frontend/package-lock.json").read_text())
    require([package["version"], lock["version"], lock["packages"][""]["version"]]
            == [version] * 3, "frontend package and both root lock versions must match")


def output(*args):
    return subprocess.check_output(args, text=True).strip()


def api(repository, path, *options):
    return json.loads(output("gh", "api", *options, f"repos/{repository}/{path}"))


def validate(env, root=ROOT):
    event = json.loads(Path(env["GITHUB_EVENT_PATH"]).read_text())
    tag, repo, sha = env["GITHUB_REF_NAME"], env["GITHUB_REPOSITORY"], env["GITHUB_SHA"]
    ref = f"refs/tags/{tag}"
    candidate = number(tag)
    require(env["GITHUB_EVENT_NAME"] == "push" and env["GITHUB_REF_TYPE"] == "tag"
            and candidate is not None and env["GITHUB_REF"] == event.get("ref") == ref,
            "expected a stable vMAJOR.MINOR.PATCH tag push")
    require(event.get("created") is True and event.get("deleted") is False
            and event.get("forced") is False and event.get("before") == "0" * 40
            and env["GITHUB_RUN_ATTEMPT"] == "1",
            "only original runs for newly created tags may publish")
    require(event["repository"]["full_name"].lower() == repo.lower(),
            "event repository mismatch")
    head = output("git", "rev-parse", "HEAD")
    require(SHA.fullmatch(head) and SHA.fullmatch(sha), "invalid checkout or GitHub SHA")
    check_markers(root, tag[1:])

    # REST refs expose the tag object; the tags endpoint exposes its peeled commit.
    # Accept annotated and lightweight tag pushes, never resolve source from main.
    live = api(repo, f"git/ref/tags/{tag}")
    require(live["ref"] == ref and live["object"]["type"] in ("tag", "commit"),
            "tag ref missing or unsupported")
    obj = live["object"]["sha"]
    require(SHA.fullmatch(obj), "invalid tag object")
    pages = api(repo, "tags?per_page=100", "--paginate", "--slurp")
    tags = {row["name"]: row["commit"]["sha"] for page in pages for row in page}
    require(tags.get(tag) == head and sha in (obj, head)
            and event.get("after") in (obj, head)
            and (live["object"]["type"] != "commit" or obj == head),
            "live tag or event no longer identifies the checked-out release commit")
    require(not any(number(name) and number(name) > candidate for name in tags),
            "a newer stable tag exists; latest must not go backwards")
    releases = api(repo, "releases?per_page=100", "--paginate", "--slurp")
    require(not any(number(row["tag_name"]) and number(row["tag_name"]) >= candidate
                    for page in releases for row in page),
            "an equal or newer GitHub Release exists; refusing to republish")
    return tag[1:], head


def main():
    version, sha = validate(os.environ)
    with open(os.environ["GITHUB_OUTPUT"], "a") as stream:
        print(f"version={version}\nsha={sha}", file=stream)
    print(f"Verified new stable version {version} at {sha}")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, OSError, subprocess.CalledProcessError) as exc:
        sys.exit(f"Release refused: {exc}")
