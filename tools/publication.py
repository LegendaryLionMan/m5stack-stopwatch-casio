"""Prepare one StopWatch release for manual sharing. Every remote request is read-only."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
PROFILE = "m5stack-stopwatch"
TAG = r"v[0-9]+\.[0-9]+\.[0-9]+"
DESTINATIONS = {
    "GitHub": "https://github.com",
    "M5Burner": "https://burner.m5stack.com/",
    "M5Ware": "https://m5ware.com/submit",
    "Hackaday": "https://hackaday.io/projects",
    "LVGL": "https://forum.lvgl.io/c/my-projects/10",
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def repository():
    remote = subprocess.check_output(
        ["git", "remote", "get-url", "origin"], cwd=ROOT, text=True, timeout=10
    ).strip()
    match = re.fullmatch(
        r"(?:https://github\.com/|git@github\.com:|ssh://git@github\.com/)"
        r"([a-zA-Z0-9-]+/[a-zA-Z0-9_.-]+?)(?:\.git)?", remote
    )
    require(match, "Expected a GitHub origin for this checkout.")
    return match[1]


def get(repo, path, accept="application/vnd.github+json"):
    return subprocess.check_output(
        ["gh", "api", "--hostname", "github.com", "--method", "GET",
         "-H", "Accept: " + accept, f"repos/{repo}{path}"],
        cwd=ROOT, timeout=90,
    )


def latest(repo, requested=None):
    info = json.loads(get(repo, ""))
    require(info.get("visibility") == "public" and info.get("private") is False,
            "Sharing is disabled for non-public repositories.")
    require(info["full_name"].lower() == repo.lower(), "Origin does not match GitHub.")
    release = json.loads(get(repo, "/releases/latest"))
    tag = release["tag_name"]
    require(release.get("draft") is False and release.get("prerelease") is False
            and release.get("published_at") and re.fullmatch(TAG, tag),
            "A published stable release is required.")
    require(requested is None or requested == tag, f"Confirm the latest published tag ({tag}).")
    return release


def commit(repo, tag):
    ref = json.loads(get(repo, f"/git/ref/tags/{tag}"))["object"]
    if ref["type"] == "tag":
        ref = json.loads(get(repo, "/git/tags/" + ref["sha"]))["object"]
    require(ref["type"] == "commit" and re.fullmatch("[0-9a-f]{40}", ref["sha"]),
            "Expected a release tag pointing to a commit.")
    return ref["sha"]


def asset(repo, release, name):
    matches = [a for a in release["assets"] if a["name"] == name]
    require(len(matches) == 1, "Missing or ambiguous release asset " + name)
    entry = matches[0]
    require(entry["state"] == "uploaded" and 0 < entry["size"] <= 16 * 1024**2,
            "Incomplete or oversized asset " + name)
    data = get(repo, f"/releases/assets/{int(entry['id'])}", "application/octet-stream")
    digest = hashlib.sha256(data).hexdigest()
    require(len(data) == entry["size"] and "sha256:" + digest == entry.get("digest"),
            "GitHub digest or size mismatch for " + name)
    return data


def asset_snapshot(release):
    # Download counts and timestamps can change during a run.
    return sorted((a["id"], a["name"], a["state"], a["size"], a.get("digest"))
                  for a in release["assets"])


def verify(repo, release, revision):
    tag = release["tag_name"]
    checks = asset(repo, release, "SHA256SUMS.txt").decode("ascii").splitlines()

    def checked(name):
        data = asset(repo, release, name)
        digest = hashlib.sha256(data).hexdigest()
        lines = [s.split() for s in checks if s.split()[-1:] == [name]]
        require(lines == [[digest, name]], "Invalid or ambiguous SHA256SUMS entry for " + name)
        return data

    raw = checked("release-metadata.json")
    meta = json.loads(raw)
    require(meta["schema_version"] == 1 and meta["version"] == tag
            and meta["commit_sha"] == revision and meta["board"] == "C152"
            and meta["chip_family"] == "ESP32-S3", "Wrong board, revision or version.")
    profile = meta["profiles"][PROFILE]
    name = f"{PROFILE}-{tag}-merged.bin"
    require(profile["profile"] == PROFILE and profile["merged_file"] == name
            and profile["install_mode"] == "fresh-install-erases-nvs",
            "Expected the default profile's merged fresh-install image.")
    image = checked(name)
    digest = hashlib.sha256(image).hexdigest()
    require(len(image) == profile["merged_bytes"] and digest == profile["merged_sha256"],
            "Merged image differs from release metadata.")
    return name, image, digest


def source(revision, path):
    """Read bytes at the verified commit. Never execute release code or follow symlinks."""
    require(re.fullmatch(r"[A-Za-z0-9 ._/-]+", path) and not path.startswith("/")
            and ".." not in path.split("/"), "Unexpected source path.")
    return subprocess.check_output(
        ["git", "cat-file", "blob", f"{revision}:{path}"], cwd=ROOT, timeout=30
    )


def settings(repo):
    path = ROOT / "tools/publication.json"
    cfg = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    require(isinstance(cfg, dict) and set(cfg) <= {"repository", "title", "summary", "build", "ui", "listings"},
            "Unknown publication settings. No automatic publishing options are supported.")
    if not cfg:
        return {}
    require(cfg.get("repository", "").lower() == repo.lower(),
            "Check tools/publication.json for a different project's settings.")
    for field in ("title", "summary", "build", "ui"):
        if field in cfg:
            require(isinstance(cfg[field], str) and cfg[field].strip(), "Empty " + field)
    require(isinstance(cfg.get("listings", {}), dict), "Expected a listing dictionary.")
    for channel, link in cfg.get("listings", {}).items():
        require(isinstance(link, str), "Expected a listing URL.")
        require(channel in DESTINATIONS and channel != "GitHub", "Unknown listing.")
        parsed = urlsplit(link)
        require(parsed.scheme == "https" and parsed.netloc == urlsplit(DESTINATIONS[channel]).netloc
                and not parsed.query and not parsed.fragment, "Use a public listing URL without tracking parameters.")
    return cfg


def drafts(repo, tag, revision, kind, cfg, title, summary, image, digest, artwork):
    base = "https://github.com/" + repo
    release = f"{base}/releases/tag/{tag}"
    links = f"Source: {base}\nRelease: {release}\n"
    if cfg.get("owner_hub"):
        links += f"Owner hub: {cfg['owner_hub']}\n"
    build = cfg.get("build", "How the controls and display fit the round M5Stack StopWatch C152.")
    ui = cfg.get("ui", "How the round display and the two buttons work together on the C152.")
    text = f"{title} · {tag}\n\n{summary}\n\n{links}"
    output = {}
    records = []
    for name, site in DESTINATIONS.items():
        existing = cfg.get("listings", {}).get(name, "")
        target = release if name == "GitHub" else (existing or site)
        if name == "GitHub":
            action = "Check existing release and owner guide"
        elif kind == "patch" and name in ("LVGL", "Hackaday", "M5Ware"):
            action = "Skip unless existing information changed"
        elif existing or kind != "launch":
            action = "Update existing entry if needed"
        else:
            action = "Search first, then create only if missing"
        records.append({"destination": name, "action": action, "url": target,
                        "status": "released" if name == "GitHub" else "unconfirmed"})
    output["GitHub.txt"] = text
    output["M5Burner.txt"] = text + "\nM5Stack StopWatch C152 · ESP32-S3\nFresh install erases saved settings.\n"
    output["M5Ware.txt"] = text + f"\nDevice: M5Stack StopWatch C152\nCreator: {repo.split('/')[0]}\nCategory: Firmware\n"
    output["Hackaday.txt"] = f"{build}\n\n{text}"
    output["LVGL.txt"] = f"{title} · LVGL on ESP32-S3\n\n{ui}\n\n{summary}\n\n{links}"
    output["review.json"] = json.dumps({
        "repository": repo, "tag": tag, "revision": revision, "kind": kind,
        "image": image, "sha256": digest, "destinations": records,
    }, indent=2) + "\n"
    output["START-HERE.md"] = f"""# {title} · {tag}

This is a review package. No external submissions were made.
Compare the drafts with the [released code]({base}/tree/{revision}) before using them.

**Warning.** Fresh installation erases saved settings. Back up the device first.
The candidate image is {image}. Its SHA-256 is {digest}.
Verify M5Burner device support and image format. Test on a C152 before public distribution.
Never distribute a device dump or share private codes. Use the release file only.

{artwork}
Check branding rights, release numbers, credentials and example data before sharing.
Add a real device photo if available. Identify simulator captures.
Read review.json for the destination list. Record accepted public URLs and reuse existing entries.
If this is an engineering milestone, consider a separate [Hackaday tip](https://hackaday.com/submit-a-tip/).
"""
    return output


def prepare(repo, release, kind, cfg):
    tag = release["tag_name"]
    revision = commit(repo, tag)
    name, image, digest = verify(repo, release, revision)
    status = json.loads(source(revision, "project-status.json"))
    branding = json.loads(source(revision, "tools/branding.json"))
    require(branding["version"] == tag[1:], "Tagged branding does not match the release.")
    cfg = dict(cfg)
    hub = branding.get("github", {}).get("homepage")
    owner, slug = repo.split("/")
    if hub and hub.rstrip("/").lower() == f"https://{owner}.github.io/{slug}".lower():
        cfg["owner_hub"] = hub
    title = cfg.get("title", status["name"])
    summary = cfg.get("summary", branding["description"])
    path = status.get("header_banner", "04. Documentation/header-banner.png")
    banner = source(revision, path)
    require(banner.startswith(b"\x89PNG\r\n\x1a\n"), "Invalid release banner.")
    width = int.from_bytes(banner[16:20], "big")
    height = int.from_bytes(banner[20:24], "big")
    art = f"Tagged banner: {width} × {height}."
    files = {name: image}
    if (width, height) == (2240, 720):
        files["header-banner.png"] = banner
    else:
        art += " Omitted. Refresh the artwork before sharing."
    for folder in ("04. Documentation", "docs"):
        path = f"{folder}/screen-elements-map.png"
        if subprocess.check_output(["git", "ls-tree", revision, "--", path], cwd=ROOT, timeout=10):
            diagram = source(revision, path)
            require(diagram.startswith(b"\x89PNG\r\n\x1a\n"), "Invalid screen map.")
            files["screen-elements-map.png"] = diagram
            break
    for folder, prefix in (("qa_screenshots", "01_"), ("tests/golden", "02-")):
        names = subprocess.check_output(
            ["git", "ls-tree", "--name-only", "-r", revision, "--", folder],
            cwd=ROOT, text=True, timeout=10,
        ).splitlines()
        match = next((n for n in names if n.startswith(folder + "/" + prefix)
                      and n.endswith(".png")), None)
        if match:
            dial = source(revision, match)
            if dial.startswith(b"\x89PNG\r\n\x1a\n") and dial[16:24] == (468).to_bytes(4, "big") * 2:
                files["dial.png"] = dial
                art += f" Dial source: {match}."
            break
    files.update(drafts(repo, tag, revision, kind, cfg, title, summary, name, digest, art))
    current = latest(repo, tag)
    require(current["id"] == release["id"] and asset_snapshot(current) == asset_snapshot(release)
            and commit(repo, tag) == revision,
            "Release changed during preparation. Restart with the current release.")
    dest = ROOT / ".tmp" / "publication"
    dest.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest) as tmp:
        staging = Path(tmp) / "files"
        staging.mkdir()
        for key, data in files.items():
            (staging / key).write_bytes(data if isinstance(data, bytes) else data.encode("utf-8"))
        directory = dest / f"{tag}-{kind}-{Path(tmp).name}"
        staging.rename(directory)
    return directory


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("status", help="Read public release eligibility without generating files.")
    create = commands.add_parser("prepare", help="Opt in once and prepare local review files.")
    create.add_argument("--tag", required=True, help="Exact latest stable GitHub tag, including v.")
    create.add_argument("--kind", required=True, choices=("launch", "patch", "feature"))
    args = parser.parse_args()
    try:
        repo = repository()
        cfg = settings(repo)
        release = latest(repo, getattr(args, "tag", None))
        if args.command == "status":
            print(f"{repo} {release['tag_name']} eligible. Sharing is off. No files written.")
            return
        directory = prepare(repo, release, args.kind, cfg)
        relative = directory.relative_to(ROOT).as_posix()
        print("Local drafts only:", relative)
        if os.environ.get("GITHUB_ACTIONS") == "true":
            with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
                print(f"directory={relative}", file=output)
    except (OSError, ValueError, KeyError, TypeError, AttributeError, subprocess.SubprocessError) as error:
        parser.exit(1, f"Preparation stopped. Check GitHub access, public release and assets. {error}\n")


if __name__ == "__main__":
    main()
