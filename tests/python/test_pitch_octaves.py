import copy
import builtins
import json
from pathlib import Path
from typing import Any
import sys
import tempfile
import unittest
import zipfile
from unittest.mock import patch

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'scripts/runtime'))
from recognition.pitch_validation import validate_pitches
from recognition.octaves import recover, apply_to_notes, ignore_octave_conflicts, OctaveRecoveryUnavailable, OctaveEvidenceError, OctaveConflictError


class PitchValidationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / 'score.mxl'

    def xml(self, octaves=(5,), step='A', voice=1, x=100):
        notes = ''.join(f'<note default-x="{x}"><pitch><step>{step}</step><octave>{octave}</octave></pitch><voice>{voice}</voice><staff>1</staff></note>' for octave in octaves)
        with zipfile.ZipFile(self.path, 'w') as archive:
            archive.writestr('META-INF/container.xml', '<container><rootfile full-path="score.xml"/></container>')
            archive.writestr('score.xml', f'<score-partwise><part id="P1"><measure number="1">{notes}</measure></part></score-partwise>')

    def data(self):
        return {'headCount': 2, 'notes': [dict(interId=i, part=1, measure=1, xmlMeasure='1', staffInPart=0, xmlX=100,
            step='A', alter=0, octave=octave, writtenOctave=octave, octaveShift=1, voice=voice)
            for i, octave, voice in [(1, 4, 1), (2, 3, 0)]]}

    def test_known_native_octave_is_normalized_and_unvoiced_head_retained(self):
        self.xml()
        result = validate_pitches(self.data(), self.path)
        self.assertEqual(result['matchedMusicXmlNotes'], 1)
        self.assertEqual(result['unresolvedRhythmHeads'], 1)
        self.assertTrue(result['allHeadsRetained'])

    def test_partial_head_set_is_allowed_but_reported(self):
        self.xml()
        data = self.data()
        data['notes'] = data['notes'][:1]
        data['headCount'] = 3
        result = validate_pitches(data, self.path)
        self.assertEqual(result['matchedMusicXmlNotes'], 1)
        self.assertFalse(result['allHeadsRetained'])

    def test_octave_unisons_require_one_to_one_matching(self):
        self.xml((5, 6))
        data = self.data()
        data['notes'][1].update(writtenOctave=5, voice=1)
        self.assertEqual(validate_pitches(data, self.path)['matchedMusicXmlNotes'], 2)

    def test_wrong_step_voice_anchor_or_unexplained_octave_is_rejected(self):
        cases: list[dict[str, Any]] = [{'step': 'B'}, {'voice': 2}, {'x': 120}, {'octaves': (7,)}]
        for values in cases:
            with self.subTest(values=values):
                self.xml(**values)
                with self.assertRaises(ValueError):
                    validate_pitches(self.data(), self.path)

    def test_missing_assigned_head_is_rejected(self):
        self.xml()
        data = self.data()
        data['notes'][1]['voice'] = 1
        with self.assertRaisesRegex(ValueError, r"missingCount=1.*interId.*2.*xmlMeasure"):
            validate_pitches(data, self.path)

    def test_missing_assigned_head_can_be_reported_in_partial_mode(self):
        self.xml()
        data = self.data()
        data['notes'][1]['voice'] = 1
        result = validate_pitches(data, self.path, allow_missing_assigned=True)
        self.assertEqual(result['missingAssignedHeadIds'], [2])
        self.assertEqual(result['missingAssignedCount'], 1)
        self.assertFalse(result['allHeadsRetained'])

    def test_duplicate_xml_requires_explicit_engine_slot_provenance(self):
        self.xml((5, 5))
        data = self.data()
        with self.assertRaises(ValueError):
            validate_pitches(data, self.path)
        data['notes'][0].update(xmlExportOccurrences=2, chordId=77)
        result = validate_pitches(data, self.path)
        self.assertEqual(result['matchedMusicXmlNotes'], 1)
        self.assertEqual(result['duplicateMusicXmlOccurrences'], 1)
        self.assertEqual(result['duplicateExports'], [dict(interId=1, chordId=77, occurrences=2)])
        self.assertEqual(result['unresolvedRhythmHeads'], 1)

    def test_duplicate_slots_ignore_notation_only_differences(self):
        self.xml((5, 5))
        with zipfile.ZipFile(self.path) as archive:
            xml = archive.read('score.xml').decode()
        xml = xml.replace('<note default-x="100"><pitch>', '<note default-x="100"><notations><slur number="1"/></notations><pitch>', 1)
        xml = xml.replace('<note default-x="100"><pitch>', '<note default-x="100"><notations><slur number="2"/></notations><pitch>', 1)
        with zipfile.ZipFile(self.path, 'w') as archive:
            archive.writestr('score.xml', xml)
            archive.writestr('META-INF/container.xml', '<container><rootfile full-path="score.xml"/></container>')
        data = self.data()
        data['notes'][0].update(xmlExportOccurrences=2, chordId=77)
        result = validate_pitches(data, self.path)
        self.assertEqual(result['duplicateMusicXmlOccurrences'], 1)
        self.assertEqual(result['duplicateExports'], [dict(interId=1, chordId=77, occurrences=2)])

    def test_duplicate_slot_count_must_match_xml_exactly(self):
        data = self.data()
        data['notes'][0].update(xmlExportOccurrences=2, chordId=77)
        for octaves in ((5,), (5, 5, 5), (5, 6)):
            with self.subTest(octaves=octaves):
                self.xml(octaves)
                with self.assertRaises(ValueError):
                    validate_pitches(data, self.path)

    def test_same_pitch_duplicate_with_different_rhythm_is_rejected(self):
        self.xml((5, 5))
        with zipfile.ZipFile(self.path) as archive:
            xml = archive.read('score.xml').decode().replace('</note>', '<duration>4</duration></note>', 1)
        with zipfile.ZipFile(self.path, 'w') as archive:
            archive.writestr('different.xml', xml)
            archive.writestr('META-INF/container.xml', '<container><rootfile full-path="different.xml"/></container>')
        data = self.data()
        data['notes'][0].update(xmlExportOccurrences=2, chordId=77)
        with self.assertRaises(ValueError):
            validate_pitches(data, self.path)

    def test_sounding_octave_cannot_change_without_span_evidence(self):
        self.xml()
        data = self.data()
        data['octaveRepair'] = {'repairs': []}
        for note in data['notes']:
            note.update(staff=1, chordX=100, nativeOctaveShift=1, octaveShift=0)
        data['notes'][0]['octave'] = 8
        with self.assertRaises(ValueError):
            validate_pitches(data, self.path)

    def test_unrecovered_octave_candidate_is_rejected(self):
        self.xml()
        data = self.data()
        data['octaveShifts'] = [{'id': 99}]
        with self.assertRaises(ValueError):
            validate_pitches(data, self.path)

    def test_engine_conflict_falls_back_to_native_octave_with_warning(self):
        self.xml(octaves=(5,))
        data = {'headCount': 1, 'octaveShifts': [{'id': 99}], 'unsupported': ['conflicting-octave-shift:1'], 'warnings': [],
                'notes': [dict(interId=1, part=1, measure=1, xmlMeasure='1', staffInPart=0, xmlX=100, step='A', alter=0,
                               octave=3, writtenOctave=4, octaveShift=-1, voice=1)]}
        with self.assertRaises(ValueError):
            validate_pitches(copy.deepcopy(data), self.path)
        ignored = ignore_octave_conflicts(data, 'engine-conflict', applied=False)
        result = validate_pitches(ignored, self.path)
        self.assertEqual(result['matchedMusicXmlNotes'], 1)
        self.assertEqual(ignored['unsupported'], [])
        self.assertEqual(ignored['warnings'], ['octave-conflict-ignored:1', 'octave-recovery-ignored:engine-conflict'])
        self.assertEqual(ignored['octaveRecovery'], {'mode': 'ignored-conflicts', 'reason': 'engine-conflict',
                                                      'applied': False, 'conflicts': ['conflicting-octave-shift:1']})
        self.assertEqual((ignored['notes'][0]['octaveShift'], ignored['notes'][0]['octave']), (-1, 3))

    def test_recovered_engine_conflict_only_tolerates_changed_heads(self):
        def write_xml(first, second):
            with zipfile.ZipFile(self.path, 'w') as archive:
                archive.writestr('META-INF/container.xml', '<container><rootfile full-path="score.xml"/></container>')
                archive.writestr('score.xml', f'<score-partwise><part id="P1"><measure number="1">'
                    f'<note default-x="100"><pitch><step>A</step><octave>{first}</octave></pitch><voice>1</voice><staff>1</staff></note>'
                    f'<note default-x="200"><pitch><step>A</step><octave>{second}</octave></pitch><voice>1</voice><staff>1</staff></note>'
                    '</measure></part></score-partwise>')
        write_xml(5, 4)
        common = dict(part=1, measure=1, xmlMeasure='1', staffInPart=0, staff=1, step='A', alter=0, voice=1)
        data = {'headCount': 2, 'octaveShifts': [{'id': 99}], 'unsupported': ['conflicting-octave-shift:1'], 'warnings': [],
                'octaveRepair': {'repairs': [dict(id=1, staff=1, kind='ALTA', x1=80, x2=120, value=8)]},
                'notes': [dict(common, interId=1, xmlX=100, chordX=100, octave=5, writtenOctave=4, octaveShift=1, nativeOctaveShift=0),
                          dict(common, interId=2, xmlX=200, chordX=200, octave=4, writtenOctave=4, octaveShift=0, nativeOctaveShift=0)]}
        with self.assertRaises(ValueError):
            validate_pitches(copy.deepcopy(data), self.path)
        ignored = ignore_octave_conflicts(data, 'engine-conflict', applied=True)
        result = validate_pitches(ignored, self.path)
        self.assertEqual(result['matchedMusicXmlNotes'], 2)
        self.assertTrue(ignored['octaveRecovery']['applied'])
        # 未受恢复影响的符头仍严格校验八度：把第二个音改成 A6 后必须失败。
        write_xml(5, 6)
        with self.assertRaises(ValueError):
            validate_pitches(ignored, self.path)


class OctaveRecoveryTests(unittest.TestCase):
    def synthetic_evidence(self, root, staves, line_y=30, hook=False):
        pixels = np.full((600, 400), 255, np.uint8)
        for x in range(110, 300, 12): pixels[line_y:line_y+2, x:x+6] = 0
        if hook: pixels[line_y:line_y+14, 302:304] = 0
        Image.fromarray(pixels).save(root / 'source.png')
        data = {'interline': 10, 'octaveShifts': [{'id': 1, 'bounds': [80, line_y-12, 12, 20], 'value': 15}],
                'staves': [dict(id=i, left=0, right=399, top=[y,y], bottom=[y+40,y+40]) for i,y in enumerate(staves, 1)]}
        (root / 'notes.json').write_text(json.dumps(data))
        return root / 'notes.json', root / 'source.png', root / 'evidence.json'

    def test_hookless_header_candidate_is_rejected_with_audit_and_without_native_transposition(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            evidence = recover(*self.synthetic_evidence(root, [220]))
            self.assertEqual(evidence['repairs'], [])
            self.assertEqual(evidence['rejected'][0]['reason'], 'header-outside-staff-region')
            data = {'warnings': [], 'notes': [dict(staff=1, chordX=150, octaveShift=2, writtenOctave=4, octave=6, interId=1)]}
            note = apply_to_notes(data, evidence)['notes'][0]
            self.assertEqual(note['octave'], 4)
            self.assertEqual(note['nativeOctaveShift'], 2)
            self.assertIn('header-outside-staff-region', data['warnings'][0])

    def test_far_real_hook_remains_a_failure_and_preserves_diagnostics(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            arguments = self.synthetic_evidence(root, [220], hook=True)
            with self.assertRaises(OctaveEvidenceError): recover(*arguments)
            evidence = json.loads(arguments[2].read_text())
            self.assertTrue(evidence['unresolved'][0]['hasHook'])
            self.assertEqual(evidence['unresolved'][0]['reason'], 'staff-too-far')

    def test_ambiguous_line_between_systems_is_not_discarded_as_a_header(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            arguments = self.synthetic_evidence(root, [40, 500], line_y=300)
            with self.assertRaises(OctaveEvidenceError): recover(*arguments)
            self.assertEqual(json.loads(arguments[2].read_text())['unresolved'][0]['reason'], 'staff-too-far')

    def test_opencv_required_only_when_an_octave_candidate_exists(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            Image.new('L', (50,50), 'white').save(root/'source.png')
            original_import = builtins.__import__
            def no_cv(name, *args, **kwargs):
                if name == 'cv2':
                    raise ImportError('intentionally unavailable')
                return original_import(name, *args, **kwargs)
            with patch('builtins.__import__', side_effect=no_cv):
                (root/'notes.json').write_text(json.dumps({'interline':10, 'octaveShifts':[]}))
                self.assertEqual(recover(root/'notes.json',root/'source.png',root/'evidence.json')['repairs'], [])
                (root/'notes.json').write_text(json.dumps({'interline':10, 'octaveShifts':[{'id':1}]}))
                with self.assertRaises(OctaveRecoveryUnavailable):
                    recover(root/'notes.json',root/'source.png',root/'evidence.json')

    def test_real_dashes_and_downward_hook_select_lower_staff(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            pixels = np.full((260, 400), 255, np.uint8)
            for x in range(110, 300, 12):
                pixels[130:132, x:x+6] = 0
            pixels[130:144, 302:304] = 0
            Image.fromarray(pixels).save(root / 'source.png')
            data = {'interline': 10, 'octaveShifts': [{'id': 1, 'bounds': [80, 118, 12, 20], 'value': 8}],
                'staves': [dict(id=i, left=0, right=399, top=[y,y], bottom=[y+40,y+40]) for i,y in [(1,40),(2,180)]]}
            (root/'notes.json').write_text(json.dumps(data))
            evidence = recover(root/'notes.json', root/'source.png', root/'evidence.json')
            self.assertEqual(len(evidence['repairs']), 1)
            self.assertEqual(evidence['repairs'][0]['staff'], 2)
            self.assertEqual(evidence['repairs'][0]['kind'], 'ALTA')
            self.assertTrue(evidence['repairs'][0]['hasHook'])
            # A solid line or numeral alone must not produce an octave span.
            pixels[:] = 255
            pixels[130:132, 110:300] = 0
            Image.fromarray(pixels).save(root/'source.png')
            self.assertEqual(recover(root/'notes.json', root/'source.png', root/'evidence.json')['repairs'], [])

    def test_span_applies_to_all_voices_in_its_staff_only(self):
        data = {'warnings': [], 'notes': [dict(staff=staff, chordX=x, octaveShift=0, writtenOctave=4, interId=i)
            for i,(staff,x) in enumerate([(1,50),(1,100),(1,150),(2,100)])]}
        evidence = {'repairs': [dict(staff=1,x1=75,x2=125,value=15,kind='ALTA')], 'rejected': []}
        result = apply_to_notes(copy.deepcopy(data), evidence)
        self.assertEqual([n['octave'] for n in result['notes']], [4,6,4,4])

    def test_opposite_overlapping_spans_raise_octave_conflict(self):
        data = {'warnings': [], 'notes': [dict(staff=1, chordX=100, octaveShift=0, writtenOctave=4, octave=4, interId=7)]}
        evidence = {'repairs': [dict(staff=1, x1=75, x2=125, value=8, kind='ALTA'),
                                dict(staff=1, x1=80, x2=120, value=8, kind='BASSA')], 'rejected': []}
        with self.assertRaises(OctaveConflictError) as caught:
            apply_to_notes(data, evidence)
        self.assertIsInstance(caught.exception, ValueError)
        self.assertEqual(caught.exception.code, 'octave-evidence-ambiguous')




class StandaloneOctaveDiscoveryTests(unittest.TestCase):
    """引擎没有导出任何 OCTAVE 候选时的保守兜底：长虚线 + 带双孔的 8 数字。"""

    def synthetic(self, root, *, dashes=True, numeral=True, line_y=170):
        pixels = np.full((500, 600), 255, np.uint8)
        if dashes:
            for x in range(150, 504, 12):
                pixels[line_y:line_y + 2, x:x + 6] = 0
        if numeral:
            y = line_y - 14
            pixels[y:y + 19, 127:143] = 0
            pixels[y + 2:y + 8, 129:141] = 255
            pixels[y + 11:y + 17, 129:141] = 255
        Image.fromarray(pixels).save(root / 'source.png')
        notes = [dict(staff=1, chordX=x, octaveShift=0, writtenOctave=5, octave=5, interId=i)
                 for i, x in enumerate([148, 300, 400, 520], 1)]
        data = {'interline': 10, 'octaveShifts': [], 'warnings': [], 'notes': notes,
                'staves': [dict(id=1, left=0, right=599, top=[200, 200], bottom=[240, 240])]}
        (root / 'notes.json').write_text(json.dumps(data))
        return root / 'notes.json', root / 'source.png', root / 'evidence.json'

    def test_long_dashed_line_with_numeral_eight_recovers_span_and_shifts_notes(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            arguments = self.synthetic(root)
            evidence = recover(*arguments)
            self.assertEqual((evidence['algorithm'], evidence['version']), ('opencv-dashed-octaves-v3', 3))
            self.assertEqual(len(evidence['repairs']), 1)
            repair = evidence['repairs'][0]
            self.assertEqual((repair['id'], repair['staff'], repair['kind'], repair['value']), ('auto-octave-1', 1, 'ALTA', 8))
            self.assertEqual((repair['x1'], repair['x2'], repair['detectedBy'], repair['numeralHoles']), (125, 503, 'dashed-line-numeral', 2))
            self.assertGreaterEqual(repair['dashCount'], 24)
            data = json.loads(arguments[0].read_text())
            updated = apply_to_notes(data, evidence)
            # 148 在数字 8 下方、仍在范围内；520 在虚线末尾之后，保持记谱八度。
            self.assertEqual([note['octaveShift'] for note in updated['notes']], [1, 1, 1, 0])
            self.assertEqual([note['octave'] for note in updated['notes']], [6, 6, 6, 5])
            self.assertEqual(updated['octaveRepair']['repairs'], evidence['repairs'])

    def test_solid_line_or_missing_numeral_is_not_auto_applied(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.synthetic(root, dashes=False)
            pixels = np.asarray(Image.open(root / 'source.png').convert('L')).copy()
            pixels[170:172, 150:504] = 0
            Image.fromarray(pixels).save(root / 'source.png')
            self.assertEqual(recover(root / 'notes.json', root / 'source.png', root / 'evidence.json')['repairs'], [])
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.synthetic(root, numeral=False)
            self.assertEqual(recover(root / 'notes.json', root / 'source.png', root / 'evidence.json')['repairs'], [])

    def test_far_dashed_line_above_staff_is_not_auto_applied(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.synthetic(root, line_y=138)
            self.assertEqual(recover(root / 'notes.json', root / 'source.png', root / 'evidence.json')['repairs'], [])

if __name__ == '__main__':
    unittest.main()
