"""Regression checks for release privacy, corruption handling and safe startup."""
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import build_offline_release as build
from offline_launcher import preflight
from release_common import digest, verify_manifest
from release_common import model_paths
from engine_cache import prepare_engine


class PackagingSafetyTests(unittest.TestCase):
    def test_missing_assets_stop_before_creating_a_database(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            with self.assertRaisesRegex(RuntimeError, '离线资源缺失'):
                preflight(root, root/'data')
            self.assertFalse((root/'data').exists())

    def test_same_size_corruption_is_detected_by_full_verification(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder); asset=root/'weight.bin';asset.write_bytes(b'original')
            (root/'release-manifest.json').write_text(json.dumps({'files':[
                {'path':'weight.bin','bytes':8,'sha256':digest(asset)}]}),encoding='utf-8')
            asset.write_bytes(b'tampered')
            self.assertEqual(verify_manifest(root,full=True),['weight.bin'])

    def test_manifest_cannot_read_outside_the_package(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            (root/'release-manifest.json').write_text(json.dumps({'files':[
                {'path':'../outside.txt','bytes':0,'sha256':'unused'}]}),encoding='utf-8')
            with self.assertRaises(ValueError):verify_manifest(root,full=True)

    def test_model_corruption_is_detected_even_in_normal_startup_mode(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);name='engine/balance-baseline/models/faster-whisper-small/model.bin'
            asset=root/name;asset.parent.mkdir(parents=True);asset.write_bytes(b'original')
            (root/'release-manifest.json').write_text(json.dumps({'files':[
                {'path':name,'bytes':8,'sha256':digest(asset)}]}),encoding='utf-8')
            asset.write_bytes(b'tampered')
            self.assertEqual(verify_manifest(root),[name])

    def test_git_checkout_never_collects_untracked_user_files_or_runtime_data(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            subprocess.run(['git','init','-q',str(root)],check=True)
            for name in ['README.md','app-ui/server.py','app-ui/data/personal.db','video/private.mp4',
                         'secret.env','docs/personal-note.md']:
                p=root/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_text('fixture',encoding='utf-8')
            subprocess.run(['git','add','README.md','app-ui/server.py','app-ui/data/personal.db',
                            'video/private.mp4'],cwd=root,check=True)
            with patch.object(build,'ROOT',root):files=build.source_files()
            self.assertEqual(files,['README.md','app-ui/server.py'])

    def test_unicode_engine_cache_is_verified_and_never_collects_user_data(self):
        with tempfile.TemporaryDirectory() as folder:
            parent=Path(folder);root=parent/'中文 包';root.mkdir()
            paths=[root/'engine/balance-baseline/main.py',root/'engine/balance-baseline/config/default.yaml',*model_paths(root)]
            entries=[]
            for path in paths:
                path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(b'fixture')
                entries.append({'path':path.relative_to(root).as_posix(),'bytes':7,'sha256':digest(path)})
            private=root/'app-ui/data/personal.db';private.parent.mkdir(parents=True);private.write_bytes(b'private')
            entries.append({'path':'app-ui/data/personal.db','bytes':7,'sha256':digest(private)})
            (root/'release-manifest.json').write_text(json.dumps({'files':entries}),encoding='utf-8')
            engine=prepare_engine(root,parent/'ascii-cache')
            self.assertTrue(str(engine).isascii())
            self.assertFalse((engine.parent/'app-ui').exists())
            cached=engine/'balance-baseline/main.py';cached.write_bytes(b'altered')
            again=prepare_engine(root,parent/'ascii-cache')
            self.assertEqual(again,engine)
            self.assertEqual(cached.read_bytes(),b'fixture')


if __name__=='__main__':unittest.main()
