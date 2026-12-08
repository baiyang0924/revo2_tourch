"""Publish and verify the signed Android build for the current source commit."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

REPO = "baiyang0924/revo2_tourch"
CERT = "fefbcc55bc45306b7c0ac34087309660d489e9ace546b7ac9ae82dadf7288ecd"
APP = Path(__file__).resolve().parents[1]


def run(*args):
    return subprocess.check_output(args, cwd=APP, encoding="utf-8", errors="replace").strip()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for flag in ("apk", "notes", "build-tools"):
        parser.add_argument("--" + flag, type=Path, required=True)
    args = parser.parse_args()
    gradle = (APP / "app/build.gradle").read_text("utf-8")
    version = re.search(r"versionName '([0-9]+\.[0-9]+\.[0-9]+)'", gradle)[1]
    code = re.search(r"versionCode (\d+)", gradle)[1]
    tag = "android-v" + version
    name = "Revo2-HandStudio-" + version + ".apk"
    commit = run("git", "rev-parse", "HEAD")
    if run("git", "status", "--porcelain", "--", "."):
        raise SystemExit("Commit Android source changes before publishing.")
    if run("gh", "api", "repos/" + REPO + "/commits/main", "--jq", ".sha") != commit:
        raise SystemExit("Push this source commit to main first.")
    tools = args.build_tools.resolve()
    windows = os.name == "nt"
    with tempfile.TemporaryDirectory() as temp:
        apk = Path(temp) / name
        shutil.copyfile(args.apk, apk)
        signer = run(str(tools / ("apksigner.bat" if windows else "apksigner")), "verify", "--print-certs", str(apk))
        if re.findall(r"certificate SHA-256 digest: ([0-9a-f]+)", signer) != [CERT]:
            raise SystemExit("APK signing certificate differs from the installed app.")
        badging = run(str(tools / ("aapt.exe" if windows else "aapt")), "dump", "badging", str(apk))
        if f"name='com.revo2.handstudio' versionCode='{code}' versionName='{version}'" not in badging.splitlines()[0]:
            raise SystemExit("APK package or version does not match the source.")
        digest = "sha256:" + hashlib.sha256(apk.read_bytes()).hexdigest()
        gh = ["gh", "release"]
        repo = ["--repo", REPO]
        view = [*gh, "view", tag, *repo, "--json", "assets,isDraft,targetCommitish,url"]
        existing = subprocess.run(view, capture_output=True, encoding="utf-8", errors="replace")
        if existing.returncode:
            run(*gh, "create", tag, *repo, "--draft", "--target", commit, "--title", "Revo2 Android " + version,
                "--notes-file", str(args.notes.resolve()))
        release = json.loads(run(*view))
        if release["targetCommitish"] != commit:
            raise SystemExit("Existing release belongs to another commit.")
        asset = next((x for x in release["assets"] if x["name"] == name), None)
        if release["isDraft"] and (not asset or asset.get("digest") != digest):
            run(*gh, "upload", tag, str(apk), *repo, "--clobber")
        release = json.loads(run(*view))
        if not any(x["name"] == name and x.get("digest") == digest for x in release["assets"]):
            raise SystemExit("GitHub asset does not match the signed build.")
        if release["isDraft"]:
            run(*gh, "edit", tag, *repo, "--draft=false")
        public = json.loads(run("gh", "api", "repos/" + REPO + "/releases/tags/" + tag))
        ref = run("gh", "api", "repos/" + REPO + "/commits/" + tag, "--jq", ".sha")
        if ref != commit or public["draft"] or public["prerelease"]:
            raise SystemExit("Published tag or release state did not match.")
        for item in public["assets"]:
            if item["name"] == name and item["state"] == "uploaded" and item.get("digest") == digest:
                print(item["browser_download_url"], digest, sep="\n")
                return
        raise SystemExit("Published APK verification failed.")


if __name__ == "__main__":
    main()
