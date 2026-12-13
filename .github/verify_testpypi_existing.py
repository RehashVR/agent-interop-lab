#!/usr/bin/env python
"""Verify existing TestPyPI artifacts match local distributions before upload.

Reads TAG_VERSION from the environment, queries the TestPyPI JSON API for
the package version, and compares SHA256 digests of existing distributions
against the files in dist/.

Exit codes:
  0 - All checks pass (safe to upload or skip)
  1 - Mismatch, error, or unexpected response detected

Rules:
  - If the project/version does not exist (HTTP 404), initial upload is permitted
    ONLY after local distribution validation has succeeded.
  - If an existing distribution has an identical filename and SHA256, it is
    safe to skip (skip-existing will handle it).
  - If an existing distribution has the same filename but a different SHA256,
    the job fails.
  - If an unexpected HTTP response occurs, the job fails clearly.
  - Never silently accepts a mismatched existing artifact.
  - All metadata must be validated fail-closed before any digest comparison.
  - Local distribution directory must be validated before any HTTP request.
"""

import hashlib
import json
import os
import re
import sys
import urllib.error
import urllib.request

PACKAGE_NAME = "agent-interop-lab"
TESTPYPI_JSON_URL = "https://test.pypi.org/pypi/{package}/{version}/json"
HTTP_NOT_FOUND = 404

SHA256_HEX_RE = re.compile(r"^[0-9a-f]{64}$")


def sha256_of_file(filepath):
    """Compute the SHA256 hex digest of a file."""
    h = hashlib.sha256()
    with open(filepath, "rb") as f:
        for chunk in iter(lambda: f.read(8192), b""):
            h.update(chunk)
    return h.hexdigest()


def fail(message):
    """Print an error message and exit with code 1."""
    print(f"ERROR: {message}")
    sys.exit(1)


def fetch_testpypi_json(version):
    """Fetch TestPyPI JSON metadata for a package version.

    Returns the parsed JSON dict, or None if the project/version does
    not exist (HTTP 404).

    Exits with code 1 on unexpected HTTP or network errors.
    """
    url = TESTPYPI_JSON_URL.format(package=PACKAGE_NAME, version=version)
    try:
        with urllib.request.urlopen(url) as response:
            raw = response.read()
            return json.loads(raw.decode("utf-8"))
    except urllib.error.HTTPError as e:
        if e.code == HTTP_NOT_FOUND:
            return None
        fail(f"Unexpected HTTP {e.code} fetching {url}: {e.reason}")
    except urllib.error.URLError as e:
        fail(f"Network error fetching {url}: {e.reason}")
    except json.JSONDecodeError as e:
        fail(f"Malformed JSON response from {url}: {e}")


def _validate_url_record(url_info, idx):
    """Validate a single URL record from TestPyPI metadata.

    Returns (filename, sha256_digest) after validation.
    Exits with code 1 on any structural problem.
    """
    if not isinstance(url_info, dict):
        fail(f"TestPyPI URL record at index {idx} is not an object")

    filename = url_info.get("filename")
    if not filename or not isinstance(filename, str):
        fail(f"TestPyPI URL record at index {idx} has missing or non-string filename")

    digests = url_info.get("digests")
    if not isinstance(digests, dict):
        fail(f"TestPyPI URL record '{filename}' missing 'digests' object")

    digest = digests.get("sha256")
    if not digest or not isinstance(digest, str):
        fail(f"TestPyPI URL record '{filename}' missing sha256 digest")

    if not SHA256_HEX_RE.match(digest):
        fail(f"TestPyPI URL record '{filename}' has invalid SHA256 digest: '{digest}'")

    return filename, digest


def validate_metadata_structure(metadata, version):
    """Validate the complete structure of TestPyPI metadata fail-closed.

    Returns a list of (filename, sha256_digest) tuples after full validation.
    Exits with code 1 on any structural problem.
    """
    # Top-level must be an object (dict)
    if not isinstance(metadata, dict):
        fail(f"TestPyPI metadata is not a JSON object: {type(metadata).__name__}")

    # Package information must exist with expected normalized name
    info = metadata.get("info")
    if not isinstance(info, dict):
        fail("TestPyPI metadata missing 'info' object")
    package_name = info.get("name")
    if package_name != PACKAGE_NAME:
        fail(f"TestPyPI package name mismatch: expected '{PACKAGE_NAME}', got '{package_name}'")

    # Returned version must equal TAG_VERSION
    info_version = info.get("version")
    if info_version != version:
        fail(f"TestPyPI version mismatch: expected '{version}', got '{info_version}'")

    # urls must exist and be a non-empty list when version exists
    urls = metadata.get("urls")
    if not isinstance(urls, list):
        fail("TestPyPI metadata missing 'urls' list")
    if len(urls) == 0:
        fail("TestPyPI metadata has empty 'urls' list for existing version")

    # Validate each URL record
    seen_filenames = set()
    results = []
    for idx, url_info in enumerate(urls):
        filename, digest = _validate_url_record(url_info, idx)
        if filename in seen_filenames:
            fail(f"Duplicate filename in TestPyPI metadata: '{filename}'")
        seen_filenames.add(filename)
        results.append((filename, digest))

    return results


def validate_dist_directory(version):
    """Validate the local dist/ directory fail-closed.

    Returns a list of (filename, filepath) tuples for the expected artifacts.
    Exits with code 1 on any structural problem.
    """
    dist_dir = "dist"
    if not os.path.isdir(dist_dir):
        fail("dist/ directory not found")

    wheel_name = f"agent_interop_lab-{version}-py3-none-any.whl"
    sdist_name = f"agent_interop_lab-{version}.tar.gz"

    entries = os.listdir(dist_dir)
    files = [e for e in entries if os.path.isfile(os.path.join(dist_dir, e))]

    # Reject empty directory
    if not files:
        fail("dist/ directory is empty")

    # Verify exactly one wheel and one sdist
    wheel_files = [f for f in files if f == wheel_name]
    sdist_files = [f for f in files if f == sdist_name]

    if len(wheel_files) != 1:
        fail(f"Expected exactly one wheel '{wheel_name}', found {len(wheel_files)}")
    if len(sdist_files) != 1:
        fail(f"Expected exactly one sdist '{sdist_name}', found {len(sdist_files)}")

    # Reject unexpected distribution files
    unexpected = [f for f in files if f not in (wheel_name, sdist_name)]
    if unexpected:
        fail(f"Unexpected distribution file(s) in dist/: {unexpected}")

    return [
        (wheel_name, os.path.join(dist_dir, wheel_name)),
        (sdist_name, os.path.join(dist_dir, sdist_name)),
    ]


def main():
    version = os.environ.get("TAG_VERSION")
    if not version:
        print("ERROR: TAG_VERSION environment variable not set")
        sys.exit(1)

    # 1. Validate local dist/ directory FIRST (before any HTTP request)
    # This ensures local artifacts are valid regardless of TestPyPI state
    expected_artifacts = validate_dist_directory(version)

    # Calculate local SHA256 digests
    local_digests = {}
    for filename, filepath in expected_artifacts:
        local_sha256 = sha256_of_file(filepath)
        local_digests[filename] = local_sha256
        print(f"  {filename}: SHA256={local_sha256}")

    # 2. Query TestPyPI JSON metadata
    metadata = fetch_testpypi_json(version)

    # If the version does not exist on TestPyPI, initial upload is permitted
    # (but only after local validation has succeeded)
    if metadata is None:
        print(f"Version {version} not found on TestPyPI. Initial upload permitted.")
        return

    # 3. Validate metadata structure fail-closed before any digest comparison
    url_records = validate_metadata_structure(metadata, version)

    # Build map of existing filename -> SHA256 from validated metadata
    existing = {}
    for filename, digest in url_records:
        existing[filename] = digest

    print(f"Found {len(existing)} existing distribution(s) on TestPyPI for {version}")

    # Compare existing and local artifact digests
    for filename, filepath in expected_artifacts:
        local_sha256 = sha256_of_file(filepath)
        print(f"  {filename}: SHA256={local_sha256}")

        if filename in existing:
            existing_sha256 = existing[filename]
            if local_sha256 == existing_sha256:
                print("    Matches existing TestPyPI artifact - will be skipped")
            else:
                print(f"    MISMATCH: Existing TestPyPI SHA256={existing_sha256}")
                print("    ERROR: Refusing to proceed - existing artifact has different content")
                sys.exit(1)
        else:
            print("    New file - will be uploaded")

    print("All distribution checks passed. Safe to proceed with TestPyPI upload.")


if __name__ == "__main__":
    main()
