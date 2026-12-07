import hashlib
import os
from pathlib import Path
import subprocess
import json
import sys
import types
import tempfile
import unittest
from unittest.mock import patch

from tools import apply_patches, build_version, smoke_test


def git(directory, *args):
    return subprocess.run(['git', *args], cwd=directory, check=True,
                          capture_output=True, text=True).stdout


class PatchTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        git(self.root, 'init', '-q')
        git(self.root, 'config', 'user.email', 'test@example.invalid')
        git(self.root, 'config', 'user.name', 'test')
        (self.root / 'a').write_text('one\ntwo\nthree\n')
        (self.root / 'b').write_text('one\ntwo\nthree\n')
        git(self.root, 'add', '.')
        git(self.root, 'commit', '-qm', 'base')
        (self.root / 'a').write_text('one\nchanged\nthree\n')
        (self.root / 'b').write_text('one\nchanged\nthree\n')
        self.diff = git(self.root, 'diff')
        git(self.root, 'checkout', '--', 'a', 'b')
        (self.root / 'b').write_text('one\nconflict\nthree\n')
        git(self.root, 'add', 'b')

    def test_conflict_leaves_no_conflict_markers_or_partial_hunks(self):
        status, _ = apply_patches._apply_once(str(self.root), self.diff)
        self.assertIsNone(status)
        self.assertEqual((self.root / 'a').read_text(), 'one\ntwo\nthree\n')
        self.assertEqual((self.root / 'b').read_text(), 'one\nconflict\nthree\n')
        self.assertEqual(git(self.root, 'diff', '--name-only', '--diff-filter=U'), '')
        self.assertFalse(list(self.root.glob('*.rej')))

    def test_per_file_reports_partial(self):
        patch_file = self.root / 'changes.patch'
        patch_file.write_text(self.diff)
        status, _, files = apply_patches.apply_patch(str(self.root), patch_file)
        self.assertEqual(status, 'partial')
        self.assertIn(files['a']['status'], ('applied', 'adapted'))
        self.assertEqual(files['b']['status'], 'skipped')
        self.assertEqual((self.root / 'a').read_text(), 'one\nchanged\nthree\n')
        self.assertEqual((self.root / 'b').read_text(), 'one\nconflict\nthree\n')

    def test_status_classification_with_fuzz_and_skipped(self):
        patch_file = self.root / 'changes.patch'
        patch_file.write_text(self.diff)
        with patch.object(apply_patches, '_apply_once', side_effect=[(None, 'fail'),
                         ('adapted', 'fuzz'), (None, 'fail')]):
            status, _, _ = apply_patches.apply_patch(str(self.root), patch_file)
        self.assertEqual(status, 'partial')

    def test_all_adapted_is_adapted(self):
        patch_file = self.root / 'changes.patch'
        patch_file.write_text(self.diff)
        with patch.object(apply_patches, '_apply_once', side_effect=[(None, 'fail'),
                         ('adapted', 'fuzz'), ('applied', 'clean')]):
            status, _, _ = apply_patches.apply_patch(str(self.root), patch_file)
        self.assertEqual(status, 'adapted')


class BuildTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.log = build_version.BuildLog(str(self.root / 'build.log'))

    def test_cached_inputs_checked_before_use(self):
        inputs = self.root / 'cache' / 'inputs'
        inputs.mkdir(parents=True)
        hashes = {}
        for name in build_version.INPUT_HASHES:
            content = name.encode()
            (inputs / name).write_bytes(content)
            hashes[name] = ('sha256', hashlib.sha256(content).hexdigest())
        with patch.dict(build_version.INPUT_HASHES, hashes, clear=True):
            self.assertEqual(build_version.fetch_inputs_188('unused', str(inputs.parent),
                                                            str(self.root), self.log), str(inputs))
            (inputs / '1.8.8.jar').write_bytes(b'corrupt')
            with self.assertRaisesRegex(RuntimeError, 'hash inválido'):
                build_version.fetch_inputs_188('unused', str(inputs.parent), str(self.root), self.log)

    def test_downloaded_inputs_also_checked(self):
        clone = self.root / 'clone'
        (clone / 'scripts').mkdir(parents=True)
        script = clone / 'scripts' / 'download-build-inputs.sh'
        script.write_text('mkdir -p "$1"; printf bad > "$1/mcp918.zip"; '
                          'printf bad > "$1/1.8.8.jar"; printf bad > "$1/1.8.json"\n')
        with self.assertRaisesRegex(RuntimeError, 'hash inválido'):
            build_version.fetch_inputs_188(str(clone), str(self.root / 'cache'),
                                           str(self.root), self.log)
        self.assertFalse((self.root / 'cache' / 'inputs' / 'mcp918.zip').exists())

    def test_override_receives_absolute_paths_and_manifest(self):
        # A relative workdir is deliberately used; hooks can cd anywhere.
        with tempfile.TemporaryDirectory(dir=os.getcwd()) as tmp:
            rel = os.path.relpath(tmp)
            overrides = Path(tmp) / 'override'
            overrides.mkdir()
            (overrides / 'build.sh').write_text('''set -eu
cd /
test "$MANIFEST_URL" = "https://example.invalid/manifest"
test -d "$KUACK_DIR"
test -d "$DIST_DIR"
echo hello > "$DIST_DIR/index.html"
''')
            (Path(tmp) / 'performance.patch').write_text('patch')
            stage = Path(tmp) / 'stage'
            stage.mkdir()
            ok, _ = build_version.build_override('1.2.3', rel, rel, rel, str(stage),
                                                  rel, str(overrides), 'abc', self.log, True,
                                                  'https://example.invalid/manifest')
            self.assertTrue(ok)
            self.assertTrue((stage / 'site' / 'index.html').is_file())

    def test_override_rejects_missing_patches(self):
        ok, detail = build_version.build_override('1.2.3', str(self.root), str(self.root),
                                                   str(self.root), str(self.root),
                                                   str(self.root / 'missing'), str(self.root),
                                                   'abc', self.log, True)
        self.assertFalse(ok)
        self.assertIn('patches base ausentes', detail)

    def test_cached_checkout_is_cleaned(self):
        origin = self.root / 'origin'
        origin.mkdir()
        git(origin, 'init', '-q')
        git(origin, 'config', 'user.email', 'test@example.invalid')
        git(origin, 'config', 'user.name', 'test')
        (origin / 'file').write_text('clean')
        git(origin, 'add', '.')
        git(origin, 'commit', '-qm', 'base')
        sha = git(origin, 'rev-parse', 'HEAD').strip()
        dest, _ = build_version.ensure_kuack(str(self.root / 'work'), str(origin), sha, self.log)
        (Path(dest) / 'file').write_text('dirty')
        (Path(dest) / 'extra').write_text('dirty')
        build_version.ensure_kuack(str(self.root / 'work'), str(origin), sha, self.log)
        self.assertEqual((Path(dest) / 'file').read_text(), 'clean')
        self.assertFalse((Path(dest) / 'extra').exists())


class SmokeTests(unittest.TestCase):
    def test_failed_resource_request_is_reported(self):
        class Page:
            def __init__(self):
                self.handlers = {}
            def on(self, name, handler):
                self.handlers[name] = handler
            def goto(self, *args, **kwargs):
                self.handlers['requestfailed'](types.SimpleNamespace(
                    url='http://localhost/classes.js?cache=1', failure='net::ERR_FAILED'))
            def title(self):
                return 'Kuack'
            def query_selector(self, selector):
                return object()
            def wait_for_timeout(self, duration):
                pass

        page = Page()
        browser = types.SimpleNamespace(new_page=lambda: page, close=lambda: None)
        pw = types.SimpleNamespace(chromium=types.SimpleNamespace(launch=lambda **kw: browser))
        class Context:
            def __enter__(self):
                return pw
            def __exit__(self, *args):
                pass
        fake = types.ModuleType('playwright.sync_api')
        fake.sync_playwright = Context
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / 'smoke.json'
            with patch.dict(sys.modules, {'playwright': types.ModuleType('playwright'),
                                         'playwright.sync_api': fake}), \
                 patch.object(sys, 'argv', ['smoke_test', '--url', 'http://localhost/',
                                           '--out', str(out)]):
                self.assertEqual(smoke_test.main(), 0)
            result = json.loads(out.read_text())
            self.assertEqual(result['smoke'], 'fail')
            self.assertIn('classes.js', result['detail'])


if __name__ == '__main__':
    unittest.main()
