import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'scripts/runtime'))
from clef import model_scan
from clef.font_detector import CLEF_FONT_DETECTOR_VERSION
from clef.pitch_resolver import PITCH_RULE_VERSION
from clef.scan import VERSION as CLEF_SCAN_VERSION
from clef.timeline_model import CLEF_TIMELINE_SCHEMA_VERSION
from operations.common import PipelineError
from operations.recognize import _audiveris_cache_action, _publish_attempt
from recognition import auxiliary_notes
from recognition.octaves import OCTAVE_RECOVERY_VERSION
from render.musicxml_timeline import MUSICXML_TIMELINE_VERSION


class RecognitionCacheReuseTests(unittest.TestCase):
    source_sha = 'a' * 64

    def setUp(self):
        # 默认在关闭模型漏认扫描的环境里验证旧缓存兼容；单测再显式打开开关。
        environment = patch.dict(os.environ, {}, clear=True)
        environment.start()
        self.addCleanup(environment.stop)

    def args(self):
        return SimpleNamespace(engine='audiveris', preprocess='none', music_family='auto')

    def manifest(self, **overrides):
        manifest = {
            'sourceSha256': self.source_sha,
            'preprocessing': 'none',
            'musicFamilyRequested': 'auto',
            'clefTimelineVersion': CLEF_TIMELINE_SCHEMA_VERSION,
            'pitchRuleVersion': PITCH_RULE_VERSION,
            'clefScanVersion': CLEF_SCAN_VERSION,
            'fontDetectorVersion': CLEF_FONT_DETECTOR_VERSION,
            'octaveRecoveryVersion': OCTAVE_RECOVERY_VERSION,
            'musicxmlTimelineVersion': MUSICXML_TIMELINE_VERSION,
        }
        manifest.update(overrides)
        return manifest

    def test_current_manifest_is_reused(self):
        action, changed = _audiveris_cache_action(self.manifest(), self.args(), self.source_sha)
        self.assertEqual((action, changed), ('reuse', []))

    def test_old_pipeline_versions_refresh_cache_instead_of_rejecting_retry(self):
        manifest = self.manifest(clefScanVersion=CLEF_SCAN_VERSION - 1, fontDetectorVersion=CLEF_FONT_DETECTOR_VERSION - 1,
            octaveRecoveryVersion=OCTAVE_RECOVERY_VERSION - 1, musicxmlTimelineVersion=MUSICXML_TIMELINE_VERSION - 1)
        action, changed = _audiveris_cache_action(manifest, self.args(), self.source_sha)
        self.assertEqual(action, 'refresh')
        self.assertEqual(set(changed), {'clefScanVersion', 'fontDetectorVersion', 'octaveRecoveryVersion', 'musicxmlTimelineVersion'})

    def test_missing_pipeline_version_is_treated_as_stale_cache(self):
        manifest = self.manifest()
        del manifest['fontDetectorVersion']
        action, changed = _audiveris_cache_action(manifest, self.args(), self.source_sha)
        self.assertEqual((action, changed), ('refresh', ['fontDetectorVersion']))

    def test_source_font_preprocessing_or_legacy_font_mismatch_still_rejects_reuse(self):
        cases = [
            ({'sourceSha256': 'b' * 64}, 'source'),
            ({'preprocessing': 'adaptive'}, 'preprocessing'),
            ({'musicFamilyRequested': 'bravura'}, 'font'),
        ]
        for overrides, label in cases:
            with self.subTest(label=label):
                with self.assertRaises(PipelineError) as caught:
                    _audiveris_cache_action(self.manifest(**overrides), self.args(), self.source_sha)
                self.assertEqual(caught.exception.code, 'recognition-settings-mismatch')
        legacy = self.manifest()
        del legacy['musicFamilyRequested']
        with self.assertRaises(PipelineError) as caught:
            _audiveris_cache_action(legacy, self.args(), self.source_sha)
        self.assertEqual(caught.exception.code, 'recognition-settings-mismatch')

    def scan_environment(self, **overrides):
        environment = {
            'MUSICRECOGNITION_CLEF_REVIEW': '1',
            'MUSICRECOGNITION_CLEF_REVIEW_BASE_URL': 'http://localhost',
            'MUSICRECOGNITION_CLEF_REVIEW_API_KEY': 'test',
            'MUSICRECOGNITION_CLEF_REVIEW_MODEL': 'vision-model',
            model_scan.ENABLE_ENV: '1',
        }
        environment.update(overrides)
        return environment

    def test_enabled_vlm_scan_requires_matching_fingerprint(self):
        with patch.dict(os.environ, self.scan_environment(), clear=True):
            expected = model_scan.manifest_version()
            self.assertEqual(expected, f'{model_scan.VERSION}.{model_scan.PROMPT_VERSION}.vision-model')
            self.assertEqual(_audiveris_cache_action(self.manifest(), self.args(), self.source_sha),
                             ('refresh', ['clefModelScanVersion']))
            self.assertEqual(_audiveris_cache_action(self.manifest(clefModelScanVersion=expected), self.args(), self.source_sha),
                             ('reuse', []))

    def test_changed_vlm_scan_model_refreshes_cache(self):
        with patch.dict(os.environ, self.scan_environment(), clear=True):
            old = model_scan.manifest_version()
        changed = self.scan_environment(MUSICRECOGNITION_CLEF_REVIEW_MODEL='other-model')
        with patch.dict(os.environ, changed, clear=True):
            action, names = _audiveris_cache_action(self.manifest(clefModelScanVersion=old), self.args(), self.source_sha)
        self.assertEqual((action, names), ('refresh', ['clefModelScanVersion']))

    def test_disabled_vlm_scan_refreshes_manifest_with_fingerprint(self):
        action, names = _audiveris_cache_action(self.manifest(clefModelScanVersion='1.1.vision-model'), self.args(), self.source_sha)
        self.assertEqual((action, names), ('refresh', ['clefModelScanVersion']))

    def test_enabled_auxiliary_note_scan_requires_matching_fingerprint(self):
        with patch.dict(os.environ, {auxiliary_notes.ENABLE_ENV: '1'}, clear=True):
            expected = auxiliary_notes.manifest_version()
            self.assertRegex(expected, r'^3\.copisteria-')
            self.assertEqual(_audiveris_cache_action(self.manifest(), self.args(), self.source_sha),
                             ('refresh', ['auxiliaryNoteScanVersion']))
            self.assertEqual(_audiveris_cache_action(self.manifest(auxiliaryNoteScanVersion=expected), self.args(), self.source_sha),
                             ('reuse', []))
            action, names = _audiveris_cache_action(self.manifest(auxiliaryNoteScanVersion='0.copisteria-old'), self.args(), self.source_sha)
            self.assertEqual((action, names), ('refresh', ['auxiliaryNoteScanVersion']))

    def test_publish_replaces_stale_raw_only_with_the_validated_attempt(self):
        with tempfile.TemporaryDirectory() as directory:
            job = Path(directory)
            raw = job / 'raw'
            raw.mkdir()
            (raw / 'manifest.json').write_text('old', encoding='utf-8')
            attempt = job / 'recognize-attempt'
            attempt.mkdir()
            (attempt / 'manifest.json').write_text('new', encoding='utf-8')
            _publish_attempt(attempt, raw, replace_existing=True)
            self.assertEqual((raw / 'manifest.json').read_text(encoding='utf-8'), 'new')
            self.assertFalse(attempt.exists())
            self.assertEqual(list(job.glob('raw.replaced-*')), [])


if __name__ == '__main__':
    unittest.main()
