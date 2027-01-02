"""Independent, owned register contracts. No inspected code is loaded or executed."""
import importlib.util
import json
from pathlib import Path
import struct
import subprocess
import sys
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / 'fixtures/swift-function-registers'
SCRIPT = ROOT / 'scripts/swift_function_registers_reference.py'


def module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    found = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = found
    spec.loader.exec_module(found)
    return found


R = module('function_registers_under_test', SCRIPT)
C = module('register_cases_under_test', FIXTURES / 'cases.py')


def read(name):
    return (FIXTURES / 'images' / (name + '.macho')).read_bytes()


def wanted(name):
    return (FIXTURES / 'expected-v2' / (name + '.json')).read_bytes()


def body(words):
    return [(w, R.A.decode_effect(w, 4 * i)) for i, w in enumerate(words)]


class FixtureTests(unittest.TestCase):
    def test_hand_assembly(self):
        raw = read('synthetic-registers')
        result = R.read_function_registers(raw)
        self.assertEqual(result['counts']['functions'], len(C.CASES))
        for name, row in zip(C.CASES, result['functions']):
            with self.subTest(name):
                self.assertEqual({k: row[k] for k in ('inputs', 'preservation')}, C.CASES[name][1])
        self.assertEqual(result['counts'], {'functions': 132, 'inputsComplete': 106, 'preservationComplete': 94,
                                            'preservationByConvention': 0, 'resultsComplete': 107, 'resultsByConvention': 0})
        self.assertEqual(R.canonical(result), wanted('synthetic-registers'))
        lines = [json.loads(line) for line in R.lines(result).splitlines()]
        head, rows = lines[0], lines[1:]
        self.assertEqual(head.pop('row'), 'image')
        for row in rows:
            self.assertEqual(row.pop('row'), 'function')
            self.assertEqual(row.pop('image'), head['image']['uuid'])
        self.assertEqual(dict(head, functions=rows), result)

    def test_final_machine_ir_live_ins(self):
        image = FIXTURES / 'images/compiled-registers.macho'
        output = subprocess.run([sys.executable, '-I', '-B', str(SCRIPT), str(image), '--arch', 'arm64'],
                                capture_output=True, check=True).stdout
        result = json.loads(output)
        truth = json.loads((FIXTURES / 'compiler.json').read_text())
        self.assertEqual(len(truth), 10)
        for (name, sample), row in zip(truth.items(), result['functions'], strict=True):
            with self.subTest(name):
                self.assertEqual(row['inputs'], {'state': 'complete', 'registers': sample['liveIns']})
                self.assertEqual(row['preservation'], C.answer(C.PRESERVED))
        self.assertEqual(truth['sample_unused']['liveIns'], ['x1'])
        self.assertEqual(truth['sample_constant']['liveIns'], [])
        self.assertEqual(truth['sample_eight']['liveIns'], [f'v{i}' for i in range(8)])
        self.assertEqual(output, wanted('compiled-registers'))

    def test_two_direct_callers_and_their_real_saves(self):
        document = R.read_function_registers(read('frame-registers'))
        truth = json.loads((FIXTURES / 'frames.json').read_text())
        self.assertEqual(list(truth), ['frame_leaf', 'frame_one', 'frame_two'])
        for (name, record), row in zip(truth.items(), document['functions'], strict=True):
            with self.subTest(name):
                self.assertEqual(row['inputs'], C.answer(record['liveIns']))
                self.assertEqual(row['preservation'], C.answer(C.PRESERVED))
                if name != 'frame_leaf':
                    self.assertEqual(record['saved'], ['d8', 'd9', 'fp', 'lr', 'x19', 'x20'])
                    self.assertEqual(row['inputs']['registers'], ['x0', 'x1', 'v0', 'v1'])
        self.assertEqual(R.canonical(document), wanted('frame-registers'))

    def test_last_writes_and_imported_calls(self):
        result = R.read_function_registers(read('result-registers'))
        expected = wanted('result-registers')
        for row, wanted_row in zip(result['functions'], json.loads(expected)['functions'], strict=True):
            with self.subTest(address=row['address']):
                self.assertEqual(row, wanted_row)
        self.assertEqual(result['counts'], {'functions': 35, 'inputsComplete': 17, 'preservationComplete': 19,
                                            'preservationByConvention': 10, 'resultsComplete': 18, 'resultsByConvention': 2})
        self.assertEqual(R.canonical(result), expected)

    def test_binding_refusals(self):
        self.check_bindings('binding-changes')

    def test_provider_and_page_bounds(self):
        self.check_bindings('provider-changes')

    def check_bindings(self, name):
        raw = read('result-registers')
        for edit in json.loads((FIXTURES / (name + '.json')).read_text()):
            with self.subTest(edit=edit['label']):
                copy = bytearray(raw)
                start, replacement = edit['at'], bytes(edit['bytes'])
                self.assertNotEqual(copy[start:start + len(replacement)], replacement)
                copy[start:start + len(replacement)] = replacement
                code = R.Code(bytes(copy))
                expected = {code.reader.image.base + 1128 + i * 12 for i in edit.get('remaining', [])}
                self.assertEqual(code.imports, expected)

    def test_arm64e_is_explicitly_unknown(self):
        data = bytearray(read('compiled-registers'))
        struct.pack_into('<I', data, 8, 2)
        document = R.read_function_registers(bytes(data))
        self.assertEqual(document['image']['architecture'], 'arm64e')
        self.assertEqual(document['counts'], {'functions': 10, 'preservationComplete': 0, 'inputsComplete': 0,
                                              'preservationByConvention': 0, 'resultsComplete': 0, 'resultsByConvention': 0})
        for row in document['functions']:
            self.assertEqual(row['results'], {key: dict(state='unknown', reason='arm64e') for key in ('x0', 'x1', 'd0')})
            self.assertEqual(row['inputs'], C.answer([], 'arm64e'))
            self.assertEqual(row['preservation'], C.answer([], 'arm64e'))

    def test_declines_and_refusals_have_no_function_answers(self):
        raw = bytearray(read('compiled-registers'))
        command = struct.unpack_from('<I', raw, 20)[0]
        for reason, size in [('noFunctionStarts', 0), ('functionStarts', len(raw))]:
            struct.pack_into('<I', raw, command + 12, size)
            document = R.read_function_registers(bytes(raw))
            self.assertEqual(document['declined'], reason)
            self.assertEqual(document['functions'], [])
        with self.assertRaises(R.Refusal):
            R.read_function_registers(b'not an image')

    def test_image_limits_are_refusals(self):
        for field in ('FUNCTION_LIMIT', 'WORD_LIMIT', 'WORK_LIMIT'):
            with self.subTest(field), mock.patch.object(R, field, 1), self.assertRaisesRegex(R.Refusal, 'workLimit'):
                R.read_function_registers(read('compiled-registers'))
        with mock.patch.object(R.M, 'ITEM_LIMIT', 12), self.assertRaisesRegex(R.Refusal, 'documentLimit'):
            R.read_function_registers(read('compiled-registers'))


class FlowTests(unittest.TestCase):
    def test_each_return_mask_reaches_the_continuation(self):
        # BL to an admitted function that leaves x0 alone on only one return.
        cases = [
            ([0xB4000041, 0xD2800000, 0xD65F03C0], ['x0', 'x1']),  # cbz x1,+8 / mov x0,#0 / ret
            ([0xD2800000, 0xD65F03C0], []),
        ]
        for words, inputs in cases:
            callee = R.Walk(0, body(words), {}).run()
            # STR x30,[sp,#-16]! / BL +20 / ADD x0,x0,#1 / LDR x30,[sp],#16 / RET
            caller = body([0xF81F0FFE, 0x94000005, 0x91000400, 0xF84107FE, 0xD65F03C0])
            result = R.Walk(0, caller, {24: callee}).run().row(0)
            self.assertEqual(result['inputs'], C.answer(inputs))
            self.assertEqual(result['preservation'], C.answer(C.PRESERVED))

    def test_state_limit_includes_the_last_word(self):
        code = body([0xD503201F, 0xD65F03C0])
        with mock.patch.object(R, 'STATE_LIMIT', 2):
            self.assertIsNone(R.Walk(0, code, {}).run().inputs_reason)
        with mock.patch.object(R, 'STATE_LIMIT', 1):
            self.assertEqual(R.Walk(0, code, {}).run().preservation_reason, 'functionLimit')

    def test_vector_processing_with_zero_as_source(self):
        # SCVTF s3,wzr is outside the input subset but cannot read a general register.
        result = R.Walk(0, body([0x1E2203E3, 0xD65F03C0]), {}).run()
        self.assertEqual(result.inputs_reason, 'vectorRead')
        self.assertIsNone(result.preservation_reason)
        self.assertEqual(result.kept, R.SAVED)

    def test_outside_cursor_is_not_an_instruction_visit(self):
        walk = R.Walk(0, body([0xD503201F] * 4096), {})
        self.assertEqual(walk.run().preservation_reason, 'outsideFunction')
        self.assertEqual(walk.visits, 4096)

    def test_vector_copy_and_distinct_sources(self):
        # mov.16b v8, v8 / orr.16b v8, v8, v1
        same = R.Walk(0, body([0x4EA81D08, 0xD65F03C0]), {}).run()
        self.assertEqual(same.inputs, 1 << 40)
        self.assertEqual(same.kept, R.SAVED)
        distinct = R.Walk(0, body([0x4EA11D08, 0xD65F03C0]), {}).run()
        self.assertEqual(distinct.inputs_reason, 'vectorRead')
        self.assertEqual(distinct.kept, R.SAVED & ~(1 << 40))

    def test_one_bad_uleb_and_unread_data_in_code(self):
        data = bytearray(read('frame-registers'))
        command = struct.unpack_from('<I', data, 20)[0]
        begin = struct.unpack_from('<I', data, command + 8)[0]
        data[begin:] = bytes([128] * 9 + [2] + [0] * 6)
        struct.pack_into('<I', data, command + 12, 10)
        self.assertEqual(R.read_function_registers(bytes(data))['declined'], 'functionStarts')
        original = bytearray(read('synthetic-registers'))
        data_index = struct.unpack_from('<I', original, 20)[0] + 16
        struct.pack_into('<I', original, data_index + 8, len(original))
        self.assertEqual(R.read_function_registers(bytes(original))['declined'], 'functionStarts')

    def test_frame_address_cannot_return_as_an_ordinary_pointer(self):
        callee = R.Walk(0, body([0x910003E0, 0xD65F03C0]), {}).run()  # mov x0,sp
        self.assertTrue(callee.escapes)
        result = R.Walk(0, body([0x14000008]), {32: callee}).run()
        self.assertEqual(result.inputs_reason, 'frameEscape')

    def test_more_than_one_save_requires_their_own_byte_ranges(self):
        frame = R.Frame((R.ALL, -32, (), (), ()))
        self.assertTrue(frame.write(-16, 8, 19))
        self.assertTrue(frame.write(-8, 8, 20))
        self.assertEqual(frame.load(-12, 8), (False, (1 << 19) | (1 << 20)))
        self.assertEqual(frame.load(-8, 8, 20), (True, 0))
        with self.assertRaisesRegex(R.Blocked, 'partialSave'):
            frame.write(-12, 8, 0)


if __name__ == '__main__':
    unittest.main()
