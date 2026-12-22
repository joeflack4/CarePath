#!/usr/bin/env python3
"""
Take the staging password out of Playwright's results before they are uploaded. Anyone can download them from a public repository.

  GATE_PASSWORD=... python scripts/scrub_test_results.py FOLDER

A trace records each request's headers, so also the password. If any is left afterwards, everything in the folder is deleted
and this fails.
"""
import base64
import os
import shutil
import sys
import zipfile
from pathlib import Path


def secrets(password: str) -> list[bytes]:
    """The password as it is, and as the browser sends it."""
    return [password.encode(), base64.b64encode(f"carepath:{password}".encode())]


def scrub(folder: Path, password: str) -> None:
    hidden = secrets(password)

    def clean(data: bytes) -> bytes:
        for secret in hidden:
            data = data.replace(secret, b"[removed]")
        return data

    for path in [p for p in folder.rglob("*") if p.is_file()]:
        if path.suffix != ".zip":
            path.write_bytes(clean(path.read_bytes()))
            continue
        cleaned = path.with_suffix(".cleaned")
        with zipfile.ZipFile(path) as old, zipfile.ZipFile(cleaned, "w", zipfile.ZIP_DEFLATED) as new:
            for name in old.namelist():
                new.writestr(name, clean(old.read(name)))
        cleaned.replace(path)


def holds_secret(folder: Path, password: str) -> bool:
    hidden = secrets(password)
    for path in [p for p in folder.rglob("*") if p.is_file()]:
        if path.suffix == ".zip":
            with zipfile.ZipFile(path) as archive:
                contents = [archive.read(name) for name in archive.namelist()]
        else:
            contents = [path.read_bytes()]
        if any(secret in data for data in contents for secret in hidden):
            return True
    return False


def main():
    folder, password = Path(sys.argv[1]), os.environ.get("GATE_PASSWORD", "").strip()
    if not folder.exists():
        print("There are no results to clean")
        return 0
    try:
        if not password:
            raise ValueError("GATE_PASSWORD is missing")
        scrub(folder, password)
        if holds_secret(folder, password):
            raise ValueError("the password was still there")
    except Exception as error:  # Whatever went wrong, nothing may be uploaded
        shutil.rmtree(folder)
        print(f"::error::The test results were deleted, because they could not be cleaned: {type(error).__name__}")
        return 1
    print("The password is out of the test results")
    return 0


if __name__ == "__main__":
    sys.exit(main())
