"""Stage the exact Windows installers verified by the Windows builders."""

import hashlib
from pathlib import Path


def verify_windows_artifact(path):
    """Check integrity against the digest written after production signature checks."""
    path = Path(path)
    expected = path.with_suffix(".exe.verified").read_text(encoding="ascii").strip()
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    if expected.lower() != digest.hexdigest():
        raise ValueError("Windows installer changed after signing: %s" % path.name)


def stage_windows_release(build_dir):
    """Validate both architectures before exposing either to the release uploader."""
    root = Path(build_dir)
    if any(root.glob("*.exe")):
        raise ValueError("Unexpected Windows installer outside build/signed")
    signed = root / "signed"
    installers = list(signed.glob("*.exe"))
    if len(installers) != 2 or any(
            not any(path.match(f"OpenShot-*-{arch}.exe") for path in installers)
            for arch in ("x86", "x86_64")):
        raise ValueError("Expected one signed x86 and one signed x64 installer")
    for path in installers:
        verify_windows_artifact(path)
    for path in installers:
        path.rename(root / path.name)
