"""Verify sync reproducibility, conflict behavior and protection of local work."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from scripts.sync_upstream import (
    DESTINATION,
    ROOT,
    digest,
    install,
    json_bytes,
    render,
    resolve_translations,
    verify_managed,
)


def test_translation_references_and_embedded_text() -> None:
    data = {
        "homeassistant/strings.json": {"common": {"label": "PIN"}},
        "homeassistant/components/apple_tv/strings.json": {
            "label": "[%key:common::label%]",
        },
    }
    assert resolve_translations(
        {"text": "Enter [%key:component::apple_tv::label%]"}, data.__getitem__
    ) == {"text": "Enter PIN"}


def test_translation_cycle_fails() -> None:
    data = {"common": {"loop": "[%key:common::loop%]"}}
    with pytest.raises(ValueError, match="Cyclic"):
        resolve_translations("[%key:common::loop%]", lambda _: data)


def test_missing_translation_fails() -> None:
    with pytest.raises(KeyError):
        resolve_translations("[%key:common::missing%]", lambda _: {})


@pytest.fixture
def sync_fixture(tmp_path: Path) -> tuple[Path, Path]:
    root = tmp_path / "downstream"
    root.mkdir()
    shutil.copy(ROOT / "downstream.json", root)
    shutil.copytree(ROOT / "patches", root / "patches")
    source = tmp_path / "source"
    source.mkdir()
    shutil.copytree(
        ROOT / DESTINATION, source / DESTINATION, ignore=shutil.ignore_patterns("__pycache__")
    )
    subprocess.run(
        ["git", "apply", "--reverse", str(ROOT / "patches/0001-background-playback.patch")],
        cwd=source,
        check=True,
    )
    upstream = source / "homeassistant/components/apple_tv"
    upstream.parent.mkdir(parents=True)
    shutil.move(source / DESTINATION, upstream)
    # The fixture starts from the custom output; restore Core's exact dependency pin.
    manifest_path = upstream / "manifest.json"
    manifest = json.loads(manifest_path.read_text())
    manifest["requirements"] = ["pyatv==0.18.0"]
    manifest_path.write_bytes(json_bytes(manifest))
    (upstream / "strings.json").write_bytes(
        json_bytes(
            {
                "config": {
                    "abort": {"already_configured": "[%key:common::configured%]"},
                }
            }
        )
    )
    (source / "homeassistant/strings.json").write_bytes(
        json_bytes(
            {
                "common": {"configured": "Already configured"},
            }
        )
    )
    (source / "pyproject.toml").write_text('[project]\nrequires-python = ">=3.14.2"\n')
    (source / ".python-version").write_text("3.14.10\n")
    shutil.copyfile(ROOT / "LICENSE", source / "LICENSE.md")
    for args in (
        ["init", "-q"],
        ["add", "."],
        [
            "-c",
            "user.name=Test",
            "-c",
            "user.email=test@example.invalid",
            "-c",
            "commit.gpgsign=false",
            "commit",
            "-qm",
            "fixture",
        ],
        ["tag", "2026.12.1"],
    ):
        subprocess.run(["git", *args], cwd=source, check=True)
    return root, source


def test_rebuild_is_deterministic(sync_fixture: tuple[Path, Path]) -> None:
    root, source = sync_fixture
    first = render(source, "2026.12.1", root)
    install(first, root)
    second = render(source, "2026.12.1", root)
    assert first == second
    install(second, root)
    verify_managed(root)
    manifest = json.loads(first[f"{DESTINATION}/manifest.json"])
    assert manifest["domain"] == "apple_tv"
    assert manifest["version"] == "2026.12.1.1"
    assert "pyatv>=0.18.0" in manifest["requirements"]
    assert "pyatv==0.18.0" in first["requirements-test.txt"].decode().splitlines()
    assert b"[%key:" not in first[f"{DESTINATION}/translations/en.json"]
    assert (
        first[f"{DESTINATION}/remote.py"]
        == (source / "homeassistant/components/apple_tv/remote.py").read_bytes()
    )
    lock = json.loads(first["upstream-lock.json"])
    assert lock["generated_sha256"][f"{DESTINATION}/manifest.json"] == digest(
        first[f"{DESTINATION}/manifest.json"]
    )


def test_patch_conflict_leaves_checkout_untouched(sync_fixture: tuple[Path, Path]) -> None:
    root, source = sync_fixture
    generated = render(source, "2026.12.1", root)
    install(generated, root)
    patch = root / "patches/0001-background-playback.patch"
    patch.write_text(patch.read_text().replace("if self.atv is None:", "if never_matches:"))
    with pytest.raises(subprocess.CalledProcessError):
        render(source, "2026.12.1", root)
    assert all((root / p).read_bytes() == data for p, data in generated.items())


def test_sync_refuses_local_edit(sync_fixture: tuple[Path, Path]) -> None:
    root, source = sync_fixture
    generated = render(source, "2026.12.1", root)
    install(generated, root)
    target = root / DESTINATION / "media_player.py"
    target.write_text("# my existing work\n")
    with pytest.raises(ValueError, match="Managed file edited"):
        install(generated, root)
    assert target.read_text() == "# my existing work\n"


def test_sync_refuses_extra_file(sync_fixture: tuple[Path, Path]) -> None:
    root, source = sync_fixture
    generated = render(source, "2026.12.1", root)
    install(generated, root)
    target = root / DESTINATION / "my_work.py"
    target.write_text("# keep me\n")
    with pytest.raises(ValueError, match="Unmanaged integration file"):
        install(generated, root)
    assert target.read_text() == "# keep me\n"


@pytest.mark.parametrize("tag", ["dev", "2026.12.0b1", "v2026.12.1", "--upload-pack=bad"])
def test_only_stable_tags(sync_fixture: tuple[Path, Path], tag: str) -> None:
    root, source = sync_fixture
    with pytest.raises(ValueError, match="stable"):
        render(source, tag, root)


def test_failed_file_replacement_rolls_back(
    sync_fixture: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    root, source = sync_fixture
    generated = render(source, "2026.12.1", root)
    install(generated, root)
    changed = dict(generated)
    changed["hacs.json"] = b"{}\n"
    original_replace = Path.replace

    def fail_replacement(path: Path, target: Path) -> Path:
        if target == root / "hacs.json":
            raise OSError("simulated write failure")
        return original_replace(path, target)

    monkeypatch.setattr(Path, "replace", fail_replacement)
    with pytest.raises(OSError, match="simulated"):
        install(changed, root)
    assert all((root / p).read_bytes() == data for p, data in generated.items())
    assert {p.name for p in root.iterdir()} == {
        ".python-version",
        "LICENSE",
        "custom_components",
        "downstream.json",
        "hacs.json",
        "patches",
        "requirements-test.txt",
        "upstream-lock.json",
    }


def test_stable_release_lookup(monkeypatch: pytest.MonkeyPatch) -> None:
    import io

    from scripts import sync_upstream

    release = {"tag_name": "2026.12.1", "draft": False, "prerelease": False}
    monkeypatch.setattr(sync_upstream, "urlopen", lambda *a, **k: io.BytesIO(json_bytes(release)))
    assert sync_upstream.latest_stable() == "2026.12.1"


@pytest.mark.parametrize(
    "release",
    [
        {"tag_name": "2026.12.0b1", "draft": False, "prerelease": True},
        {"tag_name": "2026.12.1", "draft": True, "prerelease": False},
    ],
)
def test_unstable_release_lookup_rejected(monkeypatch: pytest.MonkeyPatch, release: dict) -> None:
    import io

    from scripts import sync_upstream

    monkeypatch.setattr(sync_upstream, "urlopen", lambda *a, **k: io.BytesIO(json_bytes(release)))
    with pytest.raises(ValueError, match="Not a stable"):
        sync_upstream.latest_stable()
