"""Offline tests: invoke the actual gate and promotion entry points with inert tools."""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
SHA = "a" * 40
OBJ = "b" * 40
DIGEST = "sha256:" + "c" * 64
VERSION = json.loads((ROOT / "frontend/package.json").read_text())["version"]
TAG = "v" + VERSION
REPO = "example/trishul-snmp-suite"

# These fixtures simulate GitHub, git and the registry; they make no network calls
# and never create a tag. Unexpected API/registry commands fail the test.
STUB = '''#!/usr/bin/env python3
import json, os, sys
from pathlib import Path
env=os.environ; args=sys.argv[1:]; name=Path(sys.argv[0]).name
def data(key): return json.loads(env[key])
def emit(obj): print(json.dumps(obj))
with open(env["TRACE"],"a") as f: print(json.dumps([name,*args]),file=f)
if name=="git" and args==["rev-parse","HEAD"]: print(env["HEAD_FIXTURE"])
elif name=="gh" and args[0]=="api":
    repo="repos/"+env["GITHUB_REPOSITORY"]+"/"
    tag=env["GITHUB_REF_NAME"]
    if args[1:]==[repo+"git/ref/tags/"+tag]: emit(data("LIVE_REF"))
    elif args[1:]==["--paginate","--slurp",repo+"tags?per_page=100"]: emit(data("LIVE_TAGS"))
    elif args[1:]==["--paginate","--slurp",repo+"releases?per_page=100"]: emit(data("LIVE_RELEASES"))
    else: sys.exit(3)
elif name=="skopeo":
    if args[0]==env.get("FAIL"): sys.exit(47)
    if args[0]=="list-tags": emit({"Tags":data("IMAGE_TAGS")})
    elif args[:2]==["inspect","--raw"] and args[2].startswith("oci-archive:"):
        emit({"manifests":[{"platform":{"os":"linux","architecture":p}} for p in data("PLATFORMS")]})
    elif args[:2]==["inspect","--raw"]: print("fixture index")
    elif args[0]=="manifest-digest":
        assert sys.stdin.read()=="fixture index\\n"
        print(env.get("OBSERVED",env["DIGEST"]))
    elif args[:3]==["copy","--all","--preserve-digests"]:
        if "--digestfile" in args: Path(args[args.index("--digestfile")+1]).write_text(env["DIGEST"])
    else: sys.exit(3)
else: sys.exit(3)
'''


class Policy(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.t = Path(tmp.name)
        self.trace = self.t / "trace"
        self.trace.touch()
        self.tree = self.t / "tree"
        for f in ("scripts/check_release_tag.py", "scripts/publish_release_image.sh", ".env.example",
                  "backend/app/__init__.py", "backend/app/core/config.py", "docker-compose.yml",
                  "install-trishul-snmp-suite.sh", "frontend/package.json", "frontend/package-lock.json"):
            dst = self.tree / f
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / f, dst)
        for tool in ("git", "gh", "skopeo"):
            p = self.t / tool
            p.write_text(STUB)
            p.chmod(0o755)
        self.env = dict(os.environ, PATH=f"{self.t}:{os.environ['PATH']}", GITHUB_EVENT_NAME="push",
                        GITHUB_REF_TYPE="tag", GITHUB_REF="refs/tags/"+TAG, GITHUB_REF_NAME=TAG,
                        GITHUB_SHA=SHA, GITHUB_RUN_ATTEMPT="1", GITHUB_REPOSITORY=REPO,
                        GITHUB_EVENT_PATH=str(self.t/"event.json"), GITHUB_OUTPUT=str(self.t/"output"),
                        TRACE=str(self.trace), HEAD_FIXTURE=SHA, IMAGE="ghcr.io/"+REPO,
                        VERSION=VERSION, RUNNER_TEMP=str(self.t), DIGEST=DIGEST,
                        IMAGE_TAGS='["latest","0.0.0"]', PLATFORMS='["amd64","arm64"]',
                        LIVE_TAGS=json.dumps([[{"name":TAG,"commit":{"sha":SHA}}]]),
                        LIVE_REF=json.dumps({"ref":"refs/tags/"+TAG,"object":{"sha":SHA,"type":"commit"}}),
                        LIVE_RELEASES="[[]]")
        self.event = dict(ref="refs/tags/"+TAG, created=True, forced=False, deleted=False,
                          before="0"*40, after=SHA, repository={"full_name":REPO})

    def call(self, changes=None, event=None, publish=False):
        Path(self.env["GITHUB_EVENT_PATH"]).write_text(json.dumps(self.event | (event or {})))
        self.trace.write_text("")
        cmd = ["bash","scripts/publish_release_image.sh"] if publish else [sys.executable,"scripts/check_release_tag.py"]
        r = subprocess.run(cmd, cwd=self.tree, env=self.env | (changes or {}), capture_output=True, text=True)
        return r.returncode, r.stdout + r.stderr

    def test_stable_tag_lightweight_and_annotated(self):
        self.assertEqual(self.call()[0], 0)
        self.assertEqual((self.t/"output").read_text(), f"version={VERSION}\nsha={SHA}\n")
        for event_sha in (OBJ,SHA):
            result = self.call({"LIVE_REF":json.dumps({"ref":self.event["ref"],"object":{"sha":OBJ,"type":"tag"}}),
                                "GITHUB_SHA":event_sha}, {"after":OBJ})
            self.assertEqual(result[0], 0, result[1])

    def test_other_events_and_moved_or_deleted_refs_fail(self):
        for event in ("pull_request","workflow_dispatch","workflow_run","workflow_call"):
            with self.subTest(event=event):
                self.assertNotEqual(self.call({"GITHUB_EVENT_NAME":event})[0], 0)
        for changes, event in [
            ({"GITHUB_REF_TYPE":"branch","GITHUB_REF":"refs/heads/main"},{"ref":"refs/heads/main"}),
            ({},{"created":False}), ({},{"deleted":True}), ({},{"forced":True}), ({},{"before":OBJ}),
            ({"GITHUB_RUN_ATTEMPT":"2"},{}), ({"GITHUB_SHA":OBJ},{}), ({"HEAD_FIXTURE":OBJ},{}),
            ({},{"after":OBJ}), ({"LIVE_TAGS":"[[]]"},{}),
            ({"LIVE_REF":json.dumps({"ref":self.event["ref"],"object":{"type":"commit","sha":OBJ}})},{}),
            ({"LIVE_RELEASES":json.dumps([[],[{"tag_name":TAG}]])},{}),
            ({"LIVE_TAGS":json.dumps([[{"name":TAG,"commit":{"sha":SHA}}],
                                      [{"name":"v99999.0.0","commit":{"sha":OBJ}}]])},{}),
        ]:
            with self.subTest(changes=changes,event=event):
                self.assertNotEqual(self.call(changes,event)[0], 0)
        for tag in ("v1.2","v1.2.03","v1.2.3-rc1","vx","v1.2.3/stage","v1.2.3+bad","v99999.0.1"):
            with self.subTest(tag=tag):
                ref="refs/tags/"+tag
                self.assertNotEqual(self.call({"GITHUB_REF":ref,"GITHUB_REF_NAME":tag},{"ref":ref})[0], 0)

    def test_each_source_version_marker_must_agree(self):
        for path in (".env.example","backend/app/__init__.py","backend/app/core/config.py",
                     "docker-compose.yml","install-trishul-snmp-suite.sh","frontend/package.json",
                     "frontend/package-lock.json"):
            p=self.tree/path
            raw=p.read_text()
            with self.subTest(path=path):
                p.write_text(raw.replace(VERSION,"99999.0.0",1))
                self.assertNotEqual(self.call()[0], 0)
            p.write_text(raw)
        p=self.tree/"frontend/package-lock.json"
        data=json.loads(p.read_text()); data["packages"][""]["version"]="99999.0.0"
        p.write_text(json.dumps(data))
        self.assertNotEqual(self.call()[0], 0)

    def test_publication_uses_verified_version_and_same_index_digest(self):
        status, out=self.call(publish=True)
        self.assertEqual(status, 0, out)
        commands=[json.loads(line) for line in self.trace.read_text().splitlines()]
        copies=[c for c in commands if c[:2]==["skopeo","copy"]]
        prefix="docker://ghcr.io/"+REPO
        self.assertEqual(len(copies),2)
        self.assertEqual(copies[0][-1],prefix+":"+VERSION)
        self.assertEqual(copies[1][-2:],[prefix+"@"+DIGEST,prefix+":latest"])
        self.assertTrue(all("--all" in c and "--preserve-digests" in c for c in copies))
        self.assertNotEqual(self.call({"OBSERVED":"sha256:"+"0"*64},publish=True)[0], 0)

    def test_no_image_writes_after_invalid_input_or_registry_error(self):
        for env in ({"GITHUB_EVENT_NAME":"workflow_dispatch"},{"GITHUB_RUN_ATTEMPT":"2"},
                    {"IMAGE_TAGS":json.dumps([VERSION])},{"IMAGE_TAGS":'["99999.0.0"]'},
                    {"PLATFORMS":'["amd64"]'},{"FAIL":"list-tags"},{"FAIL":"inspect"}):
            with self.subTest(env=env):
                self.assertNotEqual(self.call(env,publish=True)[0],0)
                self.assertNotIn('["skopeo", "copy"',self.trace.read_text())

    def test_pr89_installed_smoke_isolated_from_publication(self):
        preflight = yaml.load((ROOT/".github/workflows/pr89-preflight.yml").read_text(), Loader=yaml.BaseLoader)
        self.assertEqual(preflight["on"], {"pull_request": {"branches": ["main"], "types": ["synchronize", "reopened"]}})
        self.assertEqual(preflight["permissions"], {"contents": "read"})
        self.assertEqual(set(preflight["jobs"]), {"candidate"})
        job = preflight["jobs"]["candidate"]
        for condition in ("github.event.number == 89",
                          "github.event.pull_request.head.repo.full_name == github.repository",
                          "github.head_ref == 'fix/ui-audit-v2.5.3'",
                          "github.repository == 'tosumitdhaka/trishul-snmp-suite'"):
            self.assertIn(condition, job["if"])
        self.assertEqual(job["steps"][0]["with"]["ref"], "${{ github.event.pull_request.head.sha }}")
        self.assertEqual(job["steps"][0]["with"]["persist-credentials"], "false")
        self.assertNotIn("secrets.", str(preflight))

    def test_workflow_event_matrix_permissions_and_red_ci_gate(self):
        folder=ROOT/".github/workflows"
        flows={p.name:yaml.load(p.read_text(),Loader=yaml.BaseLoader) for p in folder.glob("*.y*ml")}
        release,ci=flows["release.yml"],flows["ci.yml"]
        self.assertEqual(release["on"],{"push":{"tags":["v*"]}})
        self.assertEqual(set(ci["on"]),{"push","pull_request","workflow_call"})
        self.assertIn("main",ci["on"]["push"]["branches"])
        self.assertEqual(ci["permissions"],{"contents":"read"})
        for name, flow in flows.items():
            if name!="release.yml":
                self.assertNotRegex(str(flow),r"packages.{0,5}write|contents.{0,5}write|gh release create|docker/build-push-action|publish_release_image")
        jobs=release["jobs"]
        self.assertEqual(jobs["ci"]["uses"],"./.github/workflows/ci.yml")
        self.assertEqual(jobs["ci"]["needs"],"validate")
        self.assertEqual(jobs["image"]["needs"],["validate","ci"])
        self.assertEqual(jobs["release"]["needs"],["validate","image"])
        self.assertEqual(release["permissions"],{"contents":"read"})
        self.assertEqual(jobs["image"]["permissions"],{"contents":"read","packages":"write"})
        self.assertEqual(jobs["release"]["permissions"],{"contents":"write"})
        self.assertIn("github.sha",jobs["validate"]["steps"][0]["with"]["ref"])
        self.assertIn("needs.validate.outputs.sha",jobs["ci"]["with"]["source_sha"])
        for job in ci["jobs"].values():
            self.assertIn("inputs.source_sha || github.sha",job["steps"][0]["with"]["ref"])
        for name in ("image","release"):
            self.assertNotIn("if",jobs[name])  # needs' default success() gate, never always()
            self.assertIn("needs.validate.outputs.sha",jobs[name]["steps"][0]["with"]["ref"])
            self.assertNotIn("continue-on-error",str(jobs[name]))
        build=next(s for s in jobs["image"]["steps"] if "docker/build-push-action" in s.get("uses",""))
        self.assertEqual(build["with"]["push"],"false")
        self.assertEqual(build["with"]["platforms"],"linux/amd64,linux/arm64")
        self.assertIn("--verify-tag",str(jobs["release"]["steps"]))


if __name__=="__main__":
    unittest.main()
