`lief.json` is the output of [LIEF](https://github.com/lief-project/LIEF) 1.0.0 (Apache License 2.0) on the
committed images under `fixtures/`, as `scripts/macho_second_opinion.py --write` records it. `count` is the number
of records; `tests/test_macho_second_opinion.py` fails when there are fewer.
