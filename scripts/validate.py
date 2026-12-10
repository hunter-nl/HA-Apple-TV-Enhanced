"""Validate the downstream artifact, with an optional publication readiness check."""

import argparse
import ast
import json
import sys
from pathlib import Path

import yaml
from awesomeversion import AwesomeVersion

from scripts.sync_upstream import DESTINATION, ROOT, digest, verify_managed


def validate(root: Path = ROOT, publication: bool = False) -> None:
    lock = json.loads((root / "upstream-lock.json").read_text())
    component = root / DESTINATION
    manifest = json.loads((component / "manifest.json").read_text())
    hacs = json.loads((root / "hacs.json").read_text())
    assert manifest["domain"] == "apple_tv"
    assert manifest["config_flow"] is True
    assert manifest["version"] == lock["integration_version"]
    assert AwesomeVersion(manifest["version"]).valid
    assert hacs["homeassistant"] == lock["tag"]
    assert (root / ".python-version").read_text().strip() == lock["python_version"]
    verify_managed(root)
    assert {p.name: digest(p.read_bytes()) for p in (root / "patches").glob("*.patch")} == lock[
        "patch_sha256"
    ]
    assert f"homeassistant=={lock['tag']}" in (root / "requirements-test.txt").read_text()
    for path in component.rglob("*.py"):
        ast.parse(path.read_text(), filename=str(path))
    for path in component.rglob("*.json"):
        data = json.loads(path.read_text())
        if path.name in ("en.json", "strings.json"):
            assert "[%key:" not in json.dumps(data), f"Unresolved translations: {path}"
    assert json.loads((component / "strings.json").read_text()) == json.loads(
        (component / "translations/en.json").read_text()
    )
    for path in [*component.glob("*.yaml"), *(root / ".github/workflows").glob("*.yml")]:
        yaml.safe_load(path.read_text())
    if publication:
        config = json.loads((root / "downstream.json").read_text())
        assert config["repository"], "Set downstream.json repository before publication"
        assert config["maintainers"], "Set downstream.json maintainers before publication"
        assert manifest["issue_tracker"] == f"https://github.com/{config['repository']}/issues"
        assert manifest["documentation"] == f"https://github.com/{config['repository']}"
    print(f"Validated {manifest['version']} (Home Assistant {lock['tag']})")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--publication", action="store_true")
    args = parser.parse_args()
    if not __debug__:
        sys.exit("Validation must run without Python optimization")
    validate(publication=args.publication)
