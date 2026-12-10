"""Rebuild the integration from a stable Core tag, then apply downstream patches."""

import argparse
import hashlib
import json
import os
import re
import subprocess
import tempfile
import tomllib
from pathlib import Path
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
UPSTREAM = "https://github.com/home-assistant/core.git"
COMPONENT = "homeassistant/components/apple_tv"
DESTINATION = "custom_components/apple_tv"
STABLE = re.compile(r"20\d{2}\.\d{1,2}\.\d+")
REFERENCE = re.compile(r"\[%key:([^%]+)%\]")


def run(*args: str, cwd: Path | None = None) -> str:
    return subprocess.check_output(args, cwd=cwd, text=True).strip()


def json_bytes(value: object) -> bytes:
    return (json.dumps(value, indent=2, ensure_ascii=False) + "\n").encode()


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def latest_stable() -> str:
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "HA-Apple-TV-Enhanced"}
    if token := os.environ.get("GH_TOKEN"):
        headers["Authorization"] = f"Bearer {token}"
    request = Request(
        "https://api.github.com/repos/home-assistant/core/releases/latest", headers=headers
    )
    with urlopen(request, timeout=60) as response:
        release = json.load(response)
    tag = release["tag_name"]
    if release["draft"] or release["prerelease"] or not STABLE.fullmatch(tag):
        raise ValueError(f"Not a stable Core release: {tag!r}")
    return tag


def resolve_translations(value: object, load_json, stack: tuple[str, ...] = ()) -> object:
    """Expand shared, component, and embedded references; fail on unknowns/cycles."""
    if isinstance(value, dict):
        return {key: resolve_translations(item, load_json, stack) for key, item in value.items()}
    if isinstance(value, list):
        return [resolve_translations(item, load_json, stack) for item in value]
    if not isinstance(value, str):
        return value

    def replace(match: re.Match) -> str:
        reference = match[1]
        if reference in stack:
            raise ValueError(f"Cyclic translation reference: {reference}")
        parts = reference.split("::")
        if parts[0] == "common":
            target = load_json("homeassistant/strings.json")
        elif parts[0] == "component" and re.fullmatch(r"[a-z0-9_]+", parts[1]):
            target = load_json(f"homeassistant/components/{parts[1]}/strings.json")
            parts = parts[2:]
        else:
            raise ValueError(f"Unsupported translation reference: {reference}")
        for part in parts:
            target = target[part]
        result = resolve_translations(target, load_json, (*stack, reference))
        if not isinstance(result, str):
            raise ValueError(f"Reference is not text: {reference}")
        return result

    return REFERENCE.sub(replace, value)


def render(source: Path, tag: str, root: Path = ROOT) -> dict[str, bytes]:
    if not STABLE.fullmatch(tag):
        raise ValueError("Only stable YYYY.M.P tags are accepted")
    commit = run("git", "rev-parse", f"refs/tags/{tag}^{{commit}}", cwd=source)
    sources: dict[str, str] = {}

    def read(path: str) -> bytes:
        data = subprocess.check_output(["git", "show", f"{commit}:{path}"], cwd=source)
        sources[path] = digest(data)
        return data

    def load_json(path: str):
        return json.loads(read(path))

    config = json.loads((root / "downstream.json").read_text())
    repository = config["repository"]
    if repository is not None and not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repository):
        raise ValueError("repository must be null or owner/repository")
    revision = config["downstream_revision"]
    if not isinstance(revision, int) or isinstance(revision, bool) or revision < 1:
        raise ValueError("downstream_revision must be a positive integer")
    if not isinstance(config["maintainers"], list) or any(
        not re.fullmatch(r"@[A-Za-z0-9-]+", owner) for owner in config["maintainers"]
    ):
        raise ValueError("maintainers must contain @GitHub usernames")
    files = run("git", "ls-tree", "-r", "--name-only", commit, COMPONENT, cwd=source).splitlines()
    generated = {path.replace(COMPONENT, DESTINATION, 1): read(path) for path in files}
    if not generated:
        raise ValueError("Upstream integration is missing")
    # Patch only an isolated candidate tree. A conflict cannot partially update the checkout.
    with tempfile.TemporaryDirectory(prefix="apple-tv-patch-") as temporary:
        stage = Path(temporary)
        for path, data in generated.items():
            target = stage / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        patches = sorted((root / "patches").glob("*.patch"))
        if not patches:
            raise ValueError("No downstream patches found")
        for patch in patches:
            run("git", "apply", "--check", str(patch.resolve()), cwd=stage)
            run("git", "apply", str(patch.resolve()), cwd=stage)
        generated = {
            path.relative_to(stage).as_posix(): path.read_bytes()
            for path in stage.rglob("*")
            if path.is_file()
        }
    manifest_path = f"{DESTINATION}/manifest.json"
    manifest = json.loads(generated[manifest_path])
    upstream_requirements = list(manifest["requirements"])
    # Let Core's shared pyatv dependency advance; keep the tested baseline pinned below.
    manifest["requirements"] = [
        requirement.replace("pyatv==", "pyatv>=", 1)
        if requirement.startswith("pyatv==")
        else requirement
        for requirement in upstream_requirements
    ]
    manifest["version"] = f"{tag}.{revision}"
    # Upstream code owners do not own this downstream repository.
    manifest["codeowners"] = config["maintainers"]
    if repository:
        manifest["documentation"] = f"https://github.com/{repository}"
        manifest["issue_tracker"] = f"https://github.com/{repository}/issues"
    manifest = {
        key: manifest[key]
        for key in ["domain", "name", *sorted(set(manifest) - {"domain", "name"})]
    }
    generated[manifest_path] = json_bytes(manifest)
    strings = resolve_translations(load_json(f"{COMPONENT}/strings.json"), load_json)
    generated[f"{DESTINATION}/strings.json"] = json_bytes(strings)
    generated[f"{DESTINATION}/translations/en.json"] = json_bytes(strings)
    generated["hacs.json"] = json_bytes(
        {
            "name": "Apple TV Enhanced",
            "homeassistant": tag,
            "render_readme": True,
        }
    )
    upstream_project = tomllib.loads(read("pyproject.toml").decode())
    python_version = read(".python-version")
    generated[".python-version"] = python_version
    requirements = [
        f"homeassistant=={tag}",
        *upstream_requirements,
        "pytest==9.2.0",
        "pytest-asyncio==1.5.0",
        "PyYAML==6.0.3",
        "ruff==0.17.6",
    ]
    generated["requirements-test.txt"] = ("\n".join(requirements) + "\n").encode()
    generated["LICENSE"] = read("LICENSE.md")
    lock = {
        "tag": tag,
        "commit": commit,
        "repository": UPSTREAM,
        "python_requires": upstream_project["project"]["requires-python"],
        "python_version": python_version.decode().strip(),
        "integration_version": manifest["version"],
        "source_sha256": dict(sorted(sources.items())),
        "patch_sha256": {p.name: digest(p.read_bytes()) for p in patches},
        "generated_sha256": {p: digest(data) for p, data in sorted(generated.items())},
    }
    generated["upstream-lock.json"] = json_bytes(lock)
    return generated


def verify_managed(root: Path = ROOT) -> None:
    """Refuse to replace locally changed managed files (including extra files)."""
    lock_path = root / "upstream-lock.json"
    if not lock_path.exists():
        if (root / DESTINATION).exists():
            raise ValueError("Existing integration without lock; refusing to overwrite")
        return
    lock = json.loads(lock_path.read_text())
    for path, expected in lock["generated_sha256"].items():
        target = root / path
        if not target.is_file() or digest(target.read_bytes()) != expected:
            raise ValueError(f"Managed file edited: {path}; move the change into a patch first")
    for target in (root / DESTINATION).rglob("*"):
        if target.is_file() and "__pycache__" not in target.parts:
            path = target.relative_to(root).as_posix()
            if path not in lock["generated_sha256"]:
                raise ValueError(f"Unmanaged integration file: {path}; refusing to overwrite")


def install(generated: dict[str, bytes], root: Path = ROOT) -> None:
    """Replace generated files only after rendering succeeds, rolling back on errors."""
    verify_managed(root)
    old_lock = root / "upstream-lock.json"
    previous = (
        set(json.loads(old_lock.read_text())["generated_sha256"]) if old_lock.exists() else set()
    )
    paths = previous | set(generated)
    for path in paths - previous - {"upstream-lock.json"}:
        if (root / path).exists():
            raise ValueError(f"Existing unmanaged file: {path}")
    original = {p: (root / p).read_bytes() if (root / p).exists() else None for p in paths}
    try:
        for path in sorted(paths):
            target = root / path
            if path in generated:
                if original[path] == generated[path]:
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as handle:
                    temporary = Path(handle.name)
                    try:
                        handle.write(generated[path])
                        handle.close()
                        temporary.replace(target)
                    finally:
                        temporary.unlink(missing_ok=True)
            else:
                target.unlink(missing_ok=True)
    except BaseException:
        for path, data in original.items():
            target = root / path
            if data is None:
                target.unlink(missing_ok=True)
            else:
                target.write_bytes(data)
        raise


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tag", help="Stable Core tag; default: latest stable release")
    parser.add_argument(
        "--source", type=Path, help="Existing upstream git checkout; never modified"
    )
    parser.add_argument(
        "--check", action="store_true", help="Verify pinned rebuild without writing"
    )
    args = parser.parse_args()
    lock = json.loads((ROOT / "upstream-lock.json").read_text()) if args.check else None
    tag = args.tag or (lock["tag"] if lock else latest_stable())
    if not STABLE.fullmatch(tag):
        parser.error("Only stable YYYY.M.P tags are accepted")
    with tempfile.TemporaryDirectory(prefix="apple-tv-upstream-") as temporary:
        source = args.source
        if source is None:
            source = Path(temporary) / "core"
            run(
                "git",
                "clone",
                "--depth",
                "1",
                "--branch",
                tag,
                "--filter=blob:none",
                "--sparse",
                UPSTREAM,
                str(source),
            )
            run(
                "git",
                "sparse-checkout",
                "set",
                "--skip-checks",
                COMPONENT,
                "homeassistant/strings.json",
                cwd=source,
            )
        generated = render(source.resolve(), tag)
    previous_lock = ROOT / "upstream-lock.json"
    previous = json.loads(previous_lock.read_text()) if previous_lock.exists() else None
    if (
        previous
        and tag == previous["tag"]
        and (json.loads(generated["upstream-lock.json"])["commit"] != previous["commit"])
    ):
        raise ValueError("Pinned upstream tag changed commit")
    if args.check:
        mismatches = [
            p
            for p, data in generated.items()
            if not (ROOT / p).is_file() or (ROOT / p).read_bytes() != data
        ]
        verify_managed()
        if mismatches:
            raise ValueError(f"Rebuild differs: {', '.join(mismatches)}")
        print(f"Reproducible: Core {tag}, {len(generated)} generated files")
    else:
        install(generated)
        print(f"Synchronized Core {tag}; candidate ready for validation")


if __name__ == "__main__":
    main()
