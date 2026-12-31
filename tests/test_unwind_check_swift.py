"""Registers that Swift does not preserve are left out only with evidence."""
import unittest
from dataclasses import replace

from test_unwind_check import DATA, STATED

from airs.compact import parse_compact_unwind
from airs.macho import parse_macho
from airs.macho_stubs import attribute_import_stubs
from airs.types import Limits
from airs.unwind_check import ImageCheck


class SwiftRegisterTests(unittest.TestCase):
    def test_nothing_is_left_out_of_an_image_without_swift(self):
        image = parse_macho(DATA, 'cases', Limits(), 'arm64')
        plain = replace(image, sections=tuple(s for s in image.sections if not s.name.startswith('__swift5_')))
        entries, stubs = parse_compact_unwind(image, Limits()).entries, attribute_import_stubs(image)
        with_swift, without = (ImageCheck(i, entries, stubs, None).checks for i in (image, plain))
        left_out = set()
        for function in image.functions:
            self.assertEqual(without[function.start].left_out, {})
            if 'leaves' in STATED[function.name]:
                left_out.add(function.name)
                self.assertNotEqual(without[function.start].conclude().verdict, 'agreement', function.name)
            else:
                self.assertEqual(without[function.start].conclude().verdict,
                                 with_swift[function.start].conclude().verdict, function.name)
        self.assertGreater(len(left_out), 5)

    def test_each_reason_is_named(self):
        image = parse_macho(DATA, 'cases', Limits(), 'arm64')
        checks = ImageCheck(image, parse_compact_unwind(image, Limits()).entries, attribute_import_stubs(image),
                            None).checks
        reasons = {function.name: checks[function.start].left_out for function in image.functions}
        self.assertEqual(reasons['_async_function'], {20: 'swift_async', 22: 'swift_async'})
        self.assertEqual(reasons['_returns_an_error'], {21: 'swift_error_assumed'})
        self.assertEqual(reasons['_error_seen_by_a_caller'], {21: 'swift_error_shown'})
        self.assertEqual(reasons['_changes_x21'], {21: 'swift_error_assumed'})
        self.assertEqual(reasons['_error_register_put_back'], {21: 'swift_error_assumed'})
        self.assertEqual(reasons['_error_register_saved_but_not_in_the_rule'], {})


if __name__ == '__main__':
    unittest.main()
