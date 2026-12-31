"""Hand the audit engine an image and an unwind table made in a test instead of a file."""
from contextlib import contextmanager
from dataclasses import replace
from types import MappingProxyType
from unittest.mock import patch

from airs.macho_stubs import STUB_MODEL, StubTable


@contextmanager
def typed_image(image, table):
    """Its code sections get the flags they have in a file. It has no import stubs; the stub reader takes only files."""
    image = replace(image, sections=tuple(replace(section, flags=0x80000400) if section.name == '__text' else section
                                          for section in image.sections))
    stubs = StubTable(STUB_MODEL, True, None, MappingProxyType({}), MappingProxyType({}), (), 0, 0)
    with patch('airs.engine.parse_macho', return_value=image), patch('airs.engine.parse_compact_unwind', return_value=table), \
            patch('airs.whole_function.attribute_import_stubs', return_value=stubs):
        yield
