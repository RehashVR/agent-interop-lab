#!/usr/bin/env python
"""Verify existing TestPyPI artifacts match local distributions before upload.

Reads TAG_VERSION from the environment, queries the TestPyPI JSON API for
the package version, and compares SHA256 digests of existing distributions
against the files in dist/.

Exit codes:
  0 - All checks pass (safe to upload or skip)
  1 - Mismatch, error, or unexpected response detected

Rules:
  - If the project/version does not exist (HTTP 404), initial upload is permitted.
  - If an existing distribution has an identical filename and SHA256, it is
    safe to skip (skip-existing will handle it).
  - If an existing distribution has the same filename but a different SHA256,
    the job fails.
  - If an unexpected HTTP response occurs, the job fails clearly.
  - Never silently accepts a mismatched existing artifact.
"""

import hashlib
import json
import os
import sys
import urllib.error
import urllib.request

PACKAGE_NAME = "agent-interop-lab"
TESTPYPI_JSON_URL = "https://test.pypi.org/pypi/{package}/{version}/json"


def sha256_of_file(filepath):
    """Compute the SHA256 hex digest of a file."""
    h = hashlib.sha256()
    with open(filepath, "rb") as f:
        for chunk in iter(lambda: f.read(8192), b""):
            h.update(chunk)
    return h.hexdigest()


def fetch_testpypi_json(version):
    """Fetch TestPyPI JSON metadata for a package version.

    Returns the parsed JSON dict, or None if the project/version does
    not exist (HTTP 404).

    Exits with code 1 on unexpected HTTP or network errors.
    """
    url = TESTPYPI_JSON_URL.format(package=PACKAGE_NAME, version=version)
    try:
        with urllib.request.urlopen(url) as response:
            data = json.loads(response.read().decode("utf-8"))
            return data
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None
        print(f"ERROR: Unexpected HTTP {e.code} fetching {url}: {e.reason}")
        sys.exit(1)
    except urllib.error.URLError as e:
        print(f"ERROR: Network error fetching {url}: {e.reason}")
        sys.exit(1)
    except json.JSONDecodeError as e:
        print(f"ERROR: Malformed JSON response from {url}: {e}")
        sys.exit(1)


def build_existing_map(metadata):
    """Build a map of filename -> SHA256 from TestPyPI distribution URLs."""
    existing = {}
    for url_info in metadata.get("urls", []):
        filename = url_info.get("filename")
        digest = url_info.get("digests", {}).get("sha256")
        if filename and digest:
            existing[filename] = digest
    return existing


def main():
    version = os.environ.get("TAG_VERSION")
    if not version:
        print("ERROR: TAG_VERSION environment variable not set")
        sys.exit(1)

    # Fetch existing TestPyPI metadata for this version
    metadata = fetch_testpypi_json(version)

    # If the version does not exist on TestPyPI, initial upload is permitted
    if metadata is None:
        print(f"Version {version} not found on TestPyPI. Initial upload permitted.")
        return

    # Build map of existing filename -> SHA256
    existing = build_existing_map(metadata)
    print(f"Found {len(existing)} existing distribution(s) on TestPyPI for {version}")

    # Check each local distribution file
    dist_dir = "dist"
    if not os.path.isdir(dist_dir):
        print("ERROR: dist/ directory not found")
        sys.exit(1)

    for filename in sorted(os.listdir(dist_dir)):
        filepath = os.path.join(dist_dir, filename)
        if not os.path.isfile(filepath):
            continue

        local_sha256 = sha256_of_file(filepath)
        print(f"  {filename}: SHA256={local_sha256}")

        if filename in existing:
            existing_sha256 = existing[filename]
            if local_sha256 == existing_sha256:
                print(f"    Matches existing TestPyPI artifact - will be skipped")
            else:
                print(f"    MISMATCH: Existing TestPyPI SHA256={existing_sha256}")
                print(
                    "    ERROR: Refusing to proceed - existing artifact has different content"
                )
                sys.exit(1)
        else:
            print(f"    New file - will be uploaded")

    print("All distribution checks passed. Safe to proceed with TestPyPI upload.")


if __name__ == "__main__":
    main()