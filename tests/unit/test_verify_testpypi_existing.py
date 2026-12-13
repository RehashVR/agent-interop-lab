"""Tests for .github/verify_testpypi_existing.py.

All tests run offline using mocks. No TestPyPI network access is required.
"""

import hashlib
import json
import os
import shutil
import sys
import tempfile
import urllib.error
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

# Add .github to path so we can import the module
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / ".github"))

import verify_testpypi_existing as vte


def make_fake_response(data=None, status=200, reason="OK"):
    """Create a fake response object for urllib.request.urlopen."""
    resp = MagicMock()
    resp.status = status
    resp.reason = reason
    resp.read = MagicMock(
        return_value=json.dumps(data).encode("utf-8") if data is not None else b""
    )
    resp.__enter__ = MagicMock(return_value=resp)
    resp.__exit__ = MagicMock(return_value=False)
    return resp


def make_http_error(code, reason="Error"):
    """Create a fake HTTPError for urllib.request.urlopen."""
    resp = MagicMock()
    resp.status = code
    resp.reason = reason
    resp.read.return_value = b""
    resp.headers = {}
    resp.fp = None
    return urllib.error.HTTPError("http://test.example.com", code, reason, resp.headers, resp.fp)


def make_urlopen_mock(response_or_error):
    """Wrap a response or error into a callable suitable for urlopen patching."""
    if isinstance(response_or_error, Exception):

        def raise_error(url):
            raise response_or_error

        return raise_error
    response_obj = response_or_error

    def return_response(url):
        return response_obj

    return return_response


def run_checker(version, dist_files, urlopen_mock):
    """Run vte.main() with mocked urlopen and env vars in a temp dist/ directory."""
    env = dict(os.environ)
    env["TAG_VERSION"] = version

    tmpdir = tempfile.mkdtemp()
    dist_dir = os.path.join(tmpdir, "dist")
    os.makedirs(dist_dir)

    for fname, content in dist_files.items():
        with open(os.path.join(dist_dir, fname), "w") as f:
            f.write(content)

    orig_dir = os.getcwd()
    orig_env = dict(os.environ)
    os.environ.update(env)
    os.chdir(tmpdir)

    try:
        with patch("urllib.request.urlopen", make_urlopen_mock(urlopen_mock)):
            try:
                vte.main()
                return 0
            except SystemExit as e:
                return e.code if e.code is not None else 0
    finally:
        os.chdir(orig_dir)
        os.environ.clear()
        os.environ.update(orig_env)
        shutil.rmtree(tmpdir)


class TestNoExistingProject:
    """Test: project/version returns HTTP 404."""

    def test_404_permits_initial_upload(self):
        """HTTP 404 with valid local artifacts permits initial upload."""
        rc = run_checker(
            "1.0.1",
            {
                "agent_interop_lab-1.0.1-py3-none-any.whl": "wheel content",
                "agent_interop_lab-1.0.1.tar.gz": "sdist content",
            },
            make_http_error(404, "Not Found"),
        )
        assert rc == 0

    def test_404_missing_wheel_fails(self):
        """HTTP 404 with missing wheel fails."""
        rc = run_checker(
            "1.0.1",
            {"agent_interop_lab-1.0.1.tar.gz": "sdist content"},
            make_http_error(404, "Not Found"),
        )
        assert rc != 0

    def test_404_missing_sdist_fails(self):
        """HTTP 404 with missing sdist fails."""
        rc = run_checker(
            "1.0.1",
            {"agent_interop_lab-1.0.1-py3-none-any.whl": "wheel content"},
            make_http_error(404, "Not Found"),
        )
        assert rc != 0

    def test_404_empty_dist_fails(self):
        """HTTP 404 with empty dist directory fails."""
        rc = run_checker("1.0.1", {}, make_http_error(404, "Not Found"))
        assert rc != 0


class TestMatchingArtifacts:
    """Test: existing distributions match local files."""

    def test_both_match(self):
        wheel_content = "wheel content"
        sdist_content = "sdist content"
        wheel_sha = hashlib.sha256(wheel_content.encode()).hexdigest()
        sdist_sha = hashlib.sha256(sdist_content.encode()).hexdigest()

        metadata = {
            "info": {"name": "agent-interop-lab", "version": "1.0.1"},
            "urls": [
                {
                    "filename": "agent_interop_lab-1.0.1-py3-none-any.whl",
                    "digests": {"sha256": wheel_sha},
                },
                {"filename": "agent_interop_lab-1.0.1.tar.gz", "digests": {"sha256": sdist_sha}},
            ],
        }
        rc = run_checker(
            "1.0.1",
            {
                "agent_interop_lab-1.0.1-py3-none-any.whl": wheel_content,
                "agent_interop_lab-1.0.1.tar.gz": sdist_content,
            },
            make_fake_response(metadata),
        )
        assert rc == 0

    def test_one_match_one_new(self):
        wheel_content = "wheel content"
        wheel_sha = hashlib.sha256(wheel_content.encode()).hexdigest()

        metadata = {
            "info": {"name": "agent-interop-lab", "version": "1.0.1"},
            "urls": [
                {
                    "filename": "agent_interop_lab-1.0.1-py3-none-any.whl",
                    "digests": {"sha256": wheel_sha},
                },
            ],
        }
        rc = run_checker(
            "1.0.1",
            {
                "agent_interop_lab-1.0.1-py3-none-any.whl": wheel_content,
                "agent_interop_lab-1.0.1.tar.gz": "new sdist content",
            },
            make_fake_response(metadata),
        )
        assert rc == 0


class TestMismatchedDigests:
    """Test: existing digest differs from local file."""

    def test_wheel_mismatch(self):
        existing_sha = hashlib.sha256(b"different wheel").hexdigest()

        metadata = {
            "info": {"name": "agent-interop-lab", "version": "1.0.1"},
            "urls": [
                {
                    "filename": "agent_interop_lab-1.0.1-py3-none-any.whl",
                    "digests": {"sha256": existing_sha},
                },
            ],
        }
        rc = run_checker(
            "1.0.1",
            {"agent_interop_lab-1.0.1-py3-none-any.whl": "wheel content"},
            make_fake_response(metadata),
        )
        assert rc != 0

    def test_sdist_mismatch(self):
        existing_sha = hashlib.sha256(b"different sdist").hexdigest()

        metadata = {
            "info": {"name": "agent-interop-lab", "version": "1.0.1"},
            "urls": [
                {"filename": "agent_interop_lab-1.0.1.tar.gz", "digests": {"sha256": existing_sha}},
            ],
        }
        rc = run_checker(
            "1.0.1",
            {"agent_interop_lab-1.0.1.tar.gz": "sdist content"},
            make_fake_response(metadata),
        )
        assert rc != 0


class TestMetadataStructure:
    """Test: malformed or incomplete metadata structures."""

    def test_missing_urls(self):
        metadata = {"info": {"name": "agent-interop-lab", "version": "1.0.1"}}
        rc = run_checker(
            "1.0.1",
            {"agent_interop_lab-1.0.1-py3-none-any.whl": "wheel"},
            make_fake_response(metadata),
        )
        assert rc != 0

    def test_empty_urls(self):
        metadata = {
            "info": {"name": "agent-interop-lab", "version": "1.0.1"},
            "urls": [],
        }
        rc = run_checker(
            "1.0.1",
            {"agent_interop_lab-1.0.1-py3-none-any.whl": "wheel"},
            make_fake_response(metadata),
        )
        assert rc != 0

    def test_missing_digests(self):
        metadata = {
            "info": {"name": "agent-interop-lab", "version": "1.0.1"},
            "urls": [{"filename": "agent_interop_lab-1.0.1-py3-none-any.whl"}],
        }
        rc = run_checker(
            "1.0.1",
            {"agent_interop_lab-1.0.1-py3-none-any.whl": "wheel"},
            make_fake_response(metadata),
        )
        assert rc != 0

    def test_missing_sha256(self):
        metadata = {
            "info": {"name": "agent-interop-lab", "version": "1.0.1"},
            "urls": [{"filename": "agent_interop_lab-1.0.1-py3-none-any.whl", "digests": {}}],
        }
        rc = run_checker(
            "1.0.1",
            {"agent_interop_lab-1.0.1-py3-none-any.whl": "wheel"},
            make_fake_response(metadata),
        )
        assert rc != 0

    def test_invalid_sha256_format(self):
        metadata = {
            "info": {"name": "agent-interop-lab", "version": "1.0.1"},
            "urls": [
                {
                    "filename": "agent_interop_lab-1.0.1-py3-none-any.whl",
                    "digests": {"sha256": "not-a-valid-hex-digest"},
                },
            ],
        }
        rc = run_checker(
            "1.0.1",
            {"agent_interop_lab-1.0.1-py3-none-any.whl": "wheel"},
            make_fake_response(metadata),
        )
        assert rc != 0

    def test_duplicate_filenames(self):
        sha = hashlib.sha256(b"wheel").hexdigest()
        metadata = {
            "info": {"name": "agent-interop-lab", "version": "1.0.1"},
            "urls": [
                {
                    "filename": "agent_interop_lab-1.0.1-py3-none-any.whl",
                    "digests": {"sha256": sha},
                },
                {
                    "filename": "agent_interop_lab-1.0.1-py3-none-any.whl",
                    "digests": {"sha256": sha},
                },
            ],
        }
        rc = run_checker(
            "1.0.1",
            {"agent_interop_lab-1.0.1-py3-none-any.whl": "wheel"},
            make_fake_response(metadata),
        )
        assert rc != 0

    def test_wrong_package_name(self):
        metadata = {
            "info": {"name": "different-package", "version": "1.0.1"},
            "urls": [
                {
                    "filename": "agent_interop_lab-1.0.1-py3-none-any.whl",
                    "digests": {"sha256": "a" * 64},
                },
            ],
        }
        rc = run_checker(
            "1.0.1",
            {"agent_interop_lab-1.0.1-py3-none-any.whl": "wheel"},
            make_fake_response(metadata),
        )
        assert rc != 0

    def test_wrong_returned_version(self):
        metadata = {
            "info": {"name": "agent-interop-lab", "version": "2.0.0"},
            "urls": [
                {
                    "filename": "agent_interop_lab-1.0.1-py3-none-any.whl",
                    "digests": {"sha256": "a" * 64},
                },
            ],
        }
        rc = run_checker(
            "1.0.1",
            {"agent_interop_lab-1.0.1-py3-none-any.whl": "wheel"},
            make_fake_response(metadata),
        )
        assert rc != 0

    def test_malformed_json(self):
        resp = MagicMock()
        resp.status = 200
        resp.reason = "OK"
        resp.read = MagicMock(return_value=b"{not valid json")
        resp.__enter__ = MagicMock(return_value=resp)
        resp.__exit__ = MagicMock(return_value=False)
        rc = run_checker(
            "1.0.1",
            {"agent_interop_lab-1.0.1-py3-none-any.whl": "wheel"},
            resp,
        )
        assert rc != 0


class TestNetworkErrors:
    """Test: network and HTTP errors."""

    def test_http_500(self):
        rc = run_checker(
            "1.0.1",
            {"agent_interop_lab-1.0.1-py3-none-any.whl": "wheel"},
            make_http_error(500, "Internal Server Error"),
        )
        assert rc != 0

    def test_network_error(self):
        error = urllib.error.URLError("Connection refused")
        rc = run_checker(
            "1.0.1",
            {"agent_interop_lab-1.0.1-py3-none-any.whl": "wheel"},
            error,
        )
        assert rc != 0


class TestLocalDistDirectory:
    """Test: local dist/ directory validation."""

    def _valid_metadata(self):
        """Valid metadata with one dummy distribution."""
        return make_fake_response(
            {
                "info": {"name": "agent-interop-lab", "version": "1.0.1"},
                "urls": [
                    {
                        "filename": "agent_interop_lab-1.0.1-py3-none-any.whl",
                        "digests": {"sha256": "a" * 64},
                    },
                ],
            }
        )

    def test_missing_wheel(self):
        """Missing wheel with valid metadata fails."""
        rc = run_checker(
            "1.0.1",
            {"agent_interop_lab-1.0.1.tar.gz": "sdist"},
            self._valid_metadata(),
        )
        assert rc != 0

    def test_missing_sdist(self):
        """Missing sdist with valid metadata fails."""
        rc = run_checker(
            "1.0.1",
            {"agent_interop_lab-1.0.1-py3-none-any.whl": "wheel"},
            self._valid_metadata(),
        )
        assert rc != 0

    def test_empty_dist_directory(self):
        """Empty dist directory fails even with valid metadata."""
        rc = run_checker("1.0.1", {}, self._valid_metadata())
        assert rc != 0

    def test_unexpected_file(self):
        """Unexpected distribution file fails."""
        rc = run_checker(
            "1.0.1",
            {
                "agent_interop_lab-1.0.1-py3-none-any.whl": "wheel",
                "agent_interop_lab-1.0.1.tar.gz": "sdist",
                "unexpected.txt": "unexpected",
            },
            self._valid_metadata(),
        )
        assert rc != 0


class TestHTTP404WithLocalValidation:
    """Test: HTTP 404 must still validate local artifacts first."""

    def test_404_permits_initial_upload(self):
        """HTTP 404 with valid local artifacts permits initial upload."""
        rc = run_checker(
            "1.0.1",
            {
                "agent_interop_lab-1.0.1-py3-none-any.whl": "wheel content",
                "agent_interop_lab-1.0.1.tar.gz": "sdist content",
            },
            make_http_error(404, "Not Found"),
        )
        assert rc == 0

    def test_404_missing_wheel_fails(self):
        """HTTP 404 with missing wheel fails."""
        rc = run_checker(
            "1.0.1",
            {"agent_interop_lab-1.0.1.tar.gz": "sdist content"},
            make_http_error(404, "Not Found"),
        )
        assert rc != 0

    def test_404_missing_sdist_fails(self):
        """HTTP 404 with missing sdist fails."""
        rc = run_checker(
            "1.0.1",
            {"agent_interop_lab-1.0.1-py3-none-any.whl": "wheel content"},
            make_http_error(404, "Not Found"),
        )
        assert rc != 0

    def test_404_empty_dist_fails(self):
        """HTTP 404 with empty dist directory fails."""
        rc = run_checker("1.0.1", {}, make_http_error(404, "Not Found"))
        assert rc != 0


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
