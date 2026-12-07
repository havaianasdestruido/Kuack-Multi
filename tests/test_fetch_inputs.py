import hashlib
import io
import json
import os
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tools"))
import fetch_inputs


class _FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()
        return False


class FetchInputsTests(unittest.TestCase):
    def test_hash_mismatch_fails_without_retry(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest = os.path.join(tmp, "client.jar")
            log = fetch_inputs.Logger()
            calls = []

            def fake_urlopen(req, timeout=None):
                calls.append(req.full_url)
                return _FakeResponse(b"tampered-content")

            with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen), \
                 mock.patch("time.sleep"):
                ok = fetch_inputs.download(
                    "https://example.invalid/client.jar", dest, log,
                    expected_sha1="0" * 40, attempts=2,
                )
            self.assertFalse(ok)
            self.assertEqual(len(calls), 1, "hash mismatch must NOT be retried")
            self.assertFalse(os.path.exists(dest))

    def test_network_error_retries_once(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest = os.path.join(tmp, "client.jar")
            log = fetch_inputs.Logger()
            payload = b"valid-jar-bytes"
            expected = hashlib.sha1(payload).hexdigest()
            calls = []

            def fake_urlopen(req, timeout=None):
                calls.append(req.full_url)
                if len(calls) == 1:
                    raise OSError("temporary reset")
                return _FakeResponse(payload)

            with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen), \
                 mock.patch("time.sleep"):
                ok = fetch_inputs.download(
                    "https://example.invalid/client.jar", dest, log,
                    expected_sha1=expected, attempts=2,
                )
            self.assertTrue(ok)
            self.assertEqual(len(calls), 2)
            self.assertEqual(Path(dest).read_bytes(), payload)

    def test_do_full_rejects_corrupt_cached_client_jar(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cache = root / "cache"
            out = root / "out"
            cache.mkdir()
            out.mkdir()
            (cache / "client.jar").write_bytes(b"corrupted")
            vjson = {
                "downloads": {
                    "client": {
                        "url": "https://example.invalid/client.jar",
                        "sha1": hashlib.sha1(b"expected").hexdigest(),
                    }
                }
            }
            log = fetch_inputs.Logger()
            inputs = {"attempts": []}
            with mock.patch.object(
                fetch_inputs, "discover_version",
                return_value=(vjson, "mojang-manifest", {"id": "1.16.5"}, True),
            ):
                rc = fetch_inputs.do_full(
                    "1.16.5", str(out), str(cache), "https://example.invalid/m.json",
                    log, inputs,
                )
            self.assertEqual(rc, 1)
            self.assertFalse((out / "client.jar").exists())
            self.assertEqual(inputs["attempts"][0]["reason"], "hash mismatch")

    def test_discover_and_merge_preserves_existing_curation(self):
        with tempfile.TemporaryDirectory() as tmp:
            vfile = Path(tmp) / "versions.json"
            vfile.write_text(json.dumps({
                "1.8.8": {"column": "primary", "note": "base do Kuack-1.8"},
                "1.12.2": {"column": "heavy", "note": "PC forte"},
            }), encoding="utf-8")
            manifest = {
                "versions": [
                    {"id": "1.3.2", "type": "release"},
                    {"id": "1.8.8", "type": "release"},
                    {"id": "1.8.9", "type": "release"},
                    {"id": "20w14infinite", "type": "snapshot"},
                    {"id": "1.12.2", "type": "release"},
                    {"id": "1.19", "type": "release"},
                ]
            }
            log = fetch_inputs.Logger()
            with mock.patch.object(fetch_inputs, "load_manifest", return_value=manifest):
                discovered = fetch_inputs.discover_releases_in_range(
                    "https://example.invalid/m.json", None, "1.4.0", "1.18.2", log)
            self.assertEqual(discovered, ["1.8.8", "1.8.9", "1.12.2"])

            added = fetch_inputs.merge_discovered_versions(str(vfile), discovered)
            self.assertEqual(added, ["1.8.9"])
            merged = json.loads(vfile.read_text(encoding="utf-8"))
            self.assertEqual(merged["1.8.8"], {"column": "primary", "note": "base do Kuack-1.8"})
            self.assertEqual(merged["1.12.2"], {"column": "heavy", "note": "PC forte"})
            self.assertEqual(merged["1.8.9"], {"column": "untested", "note": ""})
            self.assertEqual(list(merged.keys()), ["1.8.8", "1.8.9", "1.12.2"])

    def test_resolve_latest_yarn_build_from_metadata_xml(self):
        xml = (
            b"<metadata><versioning><versions>"
            b"<version>1.14.2+build.1</version>"
            b"<version>1.14.2+build.7</version>"
            b"<version>1.14.3+build.13</version>"
            b"<version>1.14.3+build.2</version>"
            b"</versions></versioning></metadata>"
        )
        log = fetch_inputs.Logger()
        with mock.patch("urllib.request.urlopen", return_value=_FakeResponse(xml)):
            self.assertEqual(fetch_inputs.resolve_latest_yarn_build("1.14.3", log), "13")
        with mock.patch("urllib.request.urlopen", side_effect=OSError("offline")):
            self.assertEqual(fetch_inputs.resolve_latest_yarn_build("1.14.3", log), "1")

    def test_verify_zip(self):
        with tempfile.TemporaryDirectory() as tmp:
            good = Path(tmp) / "good.zip"
            bad = Path(tmp) / "bad.zip"
            with zipfile.ZipFile(good, "w") as zf:
                zf.writestr("fields.csv", "a,b\n")
            bad.write_bytes(b"not a zip")
            log = fetch_inputs.Logger()
            self.assertTrue(fetch_inputs._verify_zip(str(good), log))
            self.assertFalse(fetch_inputs._verify_zip(str(bad), log))


if __name__ == "__main__":
    unittest.main()
