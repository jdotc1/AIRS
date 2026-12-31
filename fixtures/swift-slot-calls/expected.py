"""Write expected/, lines/, digests.json and the numbers of the README with the reference reader of the calls
through dispatch slots.

expected/NAME.json is the reference reader's document for each compiled image of manifest.json, and
lines/NAME.jsonl is that of the -O image of each source as JSON lines.
digests.json holds what the reader gives for every image of this folder, every case of cases.json and a table of
changed copies. Both pin the native reader and the reference reader to each other, byte for
byte. They are not evidence that a value is right: truth/ and the cases say that.

    python3 expected.py                   # write
    python3 expected.py --check           # compare, change nothing
    python3 expected.py --only cases      # one part: images (documents and lines, too), cases or changed
    python3 expected.py --only readme     # only the numbers of the README, counted from the files; reads no image
    python3 expected.py --same-copies     # read the changed copies that digests.json lists, choose none

What is written does not depend on --processes. With --only the other parts of digests.json stay as they are.
Which copies are listed depends on the reader: a copy whose document is that of the image is left out, and three
of four are. With --same-copies those are not looked for again; an image without copies in digests.json gets new
ones. Nothing is written when a file of the reader changes during the run.
"""
from __future__ import annotations

import argparse
from collections import deque
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from functools import lru_cache
import gc
import hashlib
import importlib.util
import json
from pathlib import Path
import re
import sys
import threading
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
PARTS = ("images", "cases", "changed")
LINES = ("classes-o", "protocols-o", "receivers-o")
PROCESSES = 3
AHEAD = 4  # copies of an image that are read before it is known whether they are needed, for each process


def load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def metadata_script():
    """The script of the metadata fixtures: outcomes, edits and the choice of the changed copies."""
    return load("swift_metadata_expected", HERE.parent / "swift-runtime-metadata" / "expected.py")


def reader_files() -> str:
    """One digest of the files that the reference reader is made of."""
    paths = [*sorted((ROOT / "scripts").glob("swift_*_reference.py")), ROOT / "src/airs/arm64_effects.py"]
    return hashlib.sha256(b"".join(path.read_bytes() for path in paths)).hexdigest()


# ---------------------------------------------------------------- in the processes

def start() -> None:
    global M, READER, IMAGES
    M, IMAGES = metadata_script(), {}
    READER = load("swift_slot_calls_reference", ROOT / "scripts/swift_slot_calls_reference.py")
    READER.read_image = READER.read_slot_calls  # the name that the metadata script calls
    # What these say depends on the word and its address alone, and nothing changes it afterwards. The copies of an
    # image differ in one word, so it is kept from one copy to the next.
    data = READER.D
    for module, name in ((data.A, "decode_effect"), (data, "classify"), (READER, "added"), (READER, "branch_form")):
        setattr(module, name, lru_cache(1 << 18)(getattr(module, name)))
    gc.collect()
    gc.freeze()


def read(name: str, edits: list, lines: bool = False) -> tuple:
    """(digest or refusal, document or None, JSON lines or None) of an image with bytes written into it."""
    if name not in IMAGES:
        IMAGES[name] = (HERE / "images" / f"{name}.macho").read_bytes()
    result, document = M.outcome(READER, M.changed(IMAGES[name], edits))
    return result, document, READER.lines(json.loads(document)) if lines else None


# ---------------------------------------------------------------- the parts

class Progress:
    """One line for each few seconds, on the error output."""

    def __init__(self):
        self.lock, self.done, self.began, self.said = threading.Lock(), {}, time.monotonic(), 0.0

    def add(self, part: str, total: int, count: int = 1) -> None:
        with self.lock:
            done = self.done.get(part, (0, 0))[0] + count
            self.done[part] = done, total
            now = time.monotonic()
            if done == total or now - self.said >= 10:
                self.said = now
                print(f"{now - self.began:5.0f} s  " + ", ".join(f"{key} {a} of {b}" for key, (a, b) in self.done.items()),
                      file=sys.stderr, flush=True)


def chosen_copies(pool, cases, name: str, base: bytes, processes: int) -> list:
    """The changed copies of one image as changed_copies of the metadata script chooses them. Which copies it tries
    does not depend on what the reader says of them, so they are listed first and read some at a time."""
    script, tried = metadata_script(), []
    data = (HERE / "images" / f"{name}.macho").read_bytes()
    document = json.loads(base)
    sites = cases.code_words(data, document)
    groups = script.interesting(data) + ([sites] * 6 if sites else [])

    class Known:
        """The reader for the document of the image itself."""
        read_image = staticmethod(lambda _: json.loads(base))

    class Blank:
        """A reader for which every copy is as the image, so that all copies are tried."""
        read_image = staticmethod(lambda _: {"image": {"sha256": ""}})

    script.changed = lambda _, edits: edits
    script.outcome = lambda _, edits: (tried.append(edits) or "", b'{"image":{}}')
    script.changed_copies(Blank, name, data, groups, cases.ROWS)

    following, reading = iter(tried), deque()

    def outcome(_, edits):
        while len(reading) < AHEAD * processes and (more := next(following, None)) is not None:
            reading.append((more, pool.submit(read, name, more)))
        asked, answer = reading.popleft()
        assert asked == edits
        return answer.result()[:2]

    script.outcome = outcome
    rows = script.changed_copies(Known, name, data, groups, cases.ROWS)
    for _, answer in reading:
        answer.cancel()
    return rows


def rendered(parts: dict) -> bytes:
    """digests.json: one line for each entry."""
    text = ['{"kind":"airs.swift-slot-calls-digests","schemaVersion":1,']
    for part in ("images", "cases"):
        text.append(f'"{part}":{{')
        text += [f"{json.dumps(name)}:{json.dumps(result)}," for name, result in parts[part].items()]
        text[-1] = text[-1][:-1] + "},"
    text.append('"changed":[')
    text += [json.dumps(row, separators=(",", ":")) + "," for row in parts["changed"]]
    text[-1] = text[-1][:-1] + "]}"
    return ("\n".join(text) + "\n").encode()


def refusals(written: dict) -> str:
    """The table of the README: the rows of the compiled images by why they have no pair or no closed set."""
    found: dict = {}
    for entry in json.loads((HERE / "manifest.json").read_text())["images"]:
        name = f"expected/{entry['name']}.json"
        for call in json.loads(written.get(name) or (HERE / name).read_bytes())["calls"]:
            said = call.get("refusal")
            if said:
                column = 2 if call["state"] == "function" else ("untracked", "noTable").index(call["reason"])
            elif call.get("closed") is False:
                said, column = {"by": call["openReason"]}, 3
            else:
                continue
            row = found.setdefault((said["by"], said.get("condition", 0)), [0, 0, 0, 0, 0])
            row[column] += 1
            row[4] += "at" in said
    lines = ["| `by` | Condition | `untracked` | `noTable` | Open `function` | Open slot | With `at` |",
             "| --- | --- | ---: | ---: | ---: | ---: | ---: |"]
    for (by, condition), row in sorted(found.items()):
        lines.append(f"| `{by}` | {condition or ''} | " + " | ".join(map(str, row)) + " |")
    lines.append("| all | | " + " | ".join(str(sum(column)) for column in zip(*found.values())) + " |")
    return "\n".join(lines)


def readme(copies: int, written: dict) -> bytes:
    """The README with its numbers, which stand between marks, counted from the files."""
    counted = {"cases": len(json.loads((HERE / "cases.json").read_text())["cases"]),
               "images": len(list((HERE / "images").glob("*.macho"))), "copies": copies}
    text = (HERE / "README.md").read_text()
    for key, number in counted.items():
        text, found = re.subn(rf"(<!--{key}-->)\d*(<!--/-->)", rf"\g<1>{number}\g<2>", text)
        if not found:
            raise SystemExit(f"README.md has no mark for the number of {key}")
    text, found = re.subn(r"(?s)(<!--refusals-->\n).*?(\n<!--/refusals-->)",
                          lambda marks: marks[1] + refusals(written) + marks[2], text)
    if not found:
        raise SystemExit("README.md has no marks for the refusals")
    return text.encode()


def files(only: str | None, processes: int, same: bool) -> dict[str, bytes]:
    written = {}
    pinned = json.loads((HERE / "digests.json").read_text())
    if only == "readme":
        return {"README.md": readme(len(pinned["changed"]), {})}
    parts = {part: pinned[part] for part in PARTS}
    wanted, before, progress = (only,) if only else PARTS, reader_files(), Progress()
    names = sorted(path.stem for path in (HERE / "images").glob("*.macho"))
    listed: dict = {}
    for name, offset, change, _ in pinned["changed"]:
        listed.setdefault(name, []).append([offset, change])
    with ProcessPoolExecutor(processes, initializer=start) as pool:
        documents = {}
        if "images" in wanted or "changed" in wanted:
            answers = {name: pool.submit(read, name, [], name in LINES) for name in names}
            for name, answer in answers.items():
                documents[name] = answer.result()
                progress.add("images", len(names))
        if "images" in wanted:
            parts["images"] = {name: found[0] for name, found in documents.items()}
            for entry in json.loads((HERE / "manifest.json").read_text())["images"]:
                written[f"expected/{entry['name']}.json"] = documents[entry["name"]][1]
            for name in LINES:
                written[f"lines/{name}.jsonl"] = documents[name][2]
        if "cases" in wanted:
            cases = json.loads((HERE / "cases.json").read_text())["cases"]
            if len({case["name"] for case in cases}) != len(cases):
                raise SystemExit("two cases have one name")
            answers = [(case["name"], pool.submit(read, case["image"], case["edits"])) for case in cases]
            parts["cases"] = {}
            for name, answer in answers:
                parts["cases"][name] = answer.result()[0]
                progress.add("cases", len(cases))
        if "changed" in wanted:
            script = load("swift_slot_calls_cases", HERE / "cases.py")

            def copies(name):
                if same and name in listed:
                    answers = [(edit, pool.submit(read, name, [edit])) for edit in listed[name]]
                    rows = [[name, *edit, answer.result()[0]] for edit, answer in answers]
                else:
                    rows = chosen_copies(pool, script, name, documents[name][1], processes)
                progress.add("changed, images", len(names))
                return rows

            # A few images at a time, so that the processes have work until the last one ends.
            with ThreadPoolExecutor(processes) as threads:
                parts["changed"] = [row for rows in threads.map(copies, names) for row in rows]
    if reader_files() != before:
        raise SystemExit("the reader changed during the run: nothing is written")
    written["digests.json"] = rendered(parts)
    written["README.md"] = readme(len(parts["changed"]), written)
    return written


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--check", action="store_true", help="compare, change nothing")
    parser.add_argument("--only", choices=(*PARTS, "readme"), help="one part")
    parser.add_argument("--same-copies", action="store_true", help="the changed copies that digests.json lists")
    parser.add_argument("--processes", type=int, choices=range(1, 7), default=PROCESSES, metavar="1-6")
    options = parser.parse_args()
    different = 0
    for name, data in files(options.only, options.processes, options.same_copies).items():
        path = HERE / name
        if path.is_file() and path.read_bytes() == data:
            continue
        different += 1
        print(("differs: " if options.check else "wrote: ") + name)
        if not options.check:
            path.parent.mkdir(exist_ok=True)
            path.write_bytes(data)
    return 1 if options.check and different else 0


if __name__ == "__main__":
    sys.exit(main())
