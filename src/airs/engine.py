"""File selection, bounded analysis orchestration and stable report assembly."""
from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections import Counter
from dataclasses import asdict, replace
import hashlib
import json
import plistlib
from pathlib import Path
import stat

from . import ANALYSIS_MODEL_VERSION, REPORT_SCHEMA_VERSION, __version__
from .audit import encoding_mode as _mode
from .body_fingerprint import exact_body_fingerprint
from .compact import parse_compact_unwind
from .macho import parse_macho
from .report import MAX_REPORT_BYTES, assumption_counts
from .types import AuditResult, Evidence, InputError, Issue, Limits
from .whole_function import WholeFunctionAudit


# The limits this model applies, by name; the others belong to historical models.
APPLIED_LIMITS = ("max_file_bytes", "max_load_commands", "max_sections", "max_functions", "max_unwind_entries",
                  "max_total_instructions", "max_evidence_per_function", "max_total_evidence", "max_total_cfg_steps")
RESERVED_BYTES = 1 << 16  # of a report, for everything but its findings, metadata ranges and input issues
GLOBAL_LIMITATIONS = [
    "This is a static model, not a proof that a binary always unwinds correctly.",
    "Unwind rules are compared at the listed calls, or in the body of a function without calls; no guarantee is made for every instruction.",
    "What a conclusion rests on beyond the ARM64 calling convention is named on it and counted separately.",
    "Instructions, branches and calls that cannot be followed, and ARM64e, leave a function unresolved.",
    "Exception personalities, LSDA behavior, runtime stack contents and executable behavior are not validated.",
    "The inspected file is read as data and is never loaded or executed.",
    "Selecting a .app analyzes its principal executable; embedded images are not recursively scanned in this version.",
]


def resolve_input(path: Path | str) -> Path:
    """Resolve a file or the principal executable of an explicitly selected .app."""
    candidate = Path(path).expanduser().resolve()
    if candidate.is_dir():
        if candidate.suffix.lower() != ".app":
            raise InputError("unsupported_directory", "Select a Mach-O file or a .app bundle; recursive scanning is not implemented")
        plist = candidate / "Contents" / "Info.plist"
        try:
            if plist.stat().st_size > 1024 * 1024:
                raise InputError("oversized_plist", "The app Info.plist exceeds the 1 MiB input limit")
            with plist.open("rb") as handle:
                raw = handle.read(1024 * 1024 + 1)
        except (OSError, ValueError, plistlib.InvalidFileException) as exc:
            raise InputError("invalid_bundle", f"Cannot read the selected app's Info.plist: {exc}") from exc
        try:
            contents = plistlib.loads(raw)
        except Exception as exc:  # Damaged input raises parser-specific types that share no useful base.
            raise InputError("invalid_bundle", f"Cannot read the selected app's Info.plist: {exc}") from exc
        name = contents.get("CFBundleExecutable") if isinstance(contents, dict) else None
        if not isinstance(name, str) or not name or name in (".", "..") or Path(name).name != name or "\\" in name:
            raise InputError("invalid_bundle_executable", "CFBundleExecutable must name one executable inside Contents/MacOS")
        candidate = candidate / "Contents" / "MacOS" / name
        resolved = candidate.resolve()
        if not resolved.is_relative_to((candidate.parent).resolve()):
            raise InputError("bundle_executable_escape", "The app executable resolves outside Contents/MacOS")
        candidate = resolved
    try:
        mode = candidate.stat().st_mode
    except OSError as exc:
        raise InputError("unreadable_input", f"Cannot access the selected input: {exc}") from exc
    if not stat.S_ISREG(mode):
        raise InputError("not_regular_file", "The input must be a regular local file")
    return candidate


def _serialize_evidence(evidence: Evidence) -> dict:
    result = asdict(evidence)
    if evidence.address is not None:
        result["address"] = hex(evidence.address)
    return {key: value for key, value in result.items() if value is not None}


def _range_evidence(function, entries, maximum: int) -> tuple[Evidence, ...]:
    """Name the metadata ranges that cover a function between them, as far as there is room."""
    retained = min(len(entries), max(0, maximum - 1))
    summary = Evidence("range_split", "Several metadata ranges cover this function; each instruction is compared with its own",
                       function.start, observed=f"{len(entries)} intersecting ranges; {len(entries) - retained} range details omitted")
    return (summary, *(Evidence("metadata_range", "Original metadata range intersecting this function; not a checked-PC claim", entry.start,
                                observed=f"preferred_vm=[{hex(entry.start)}, {hex(entry.end)}) encoding=0x{entry.encoding:08x} mode={_mode(entry.encoding)}")
                       for entry in entries[:retained]))


def _budget_result(outcome: AuditResult) -> AuditResult:
    """The outcome without its conclusion, where the report has no room for the evidence."""
    return AuditResult("unresolved", outcome.coverage if outcome.coverage != "dwarf_evaluated" else "dwarf_reference", outcome.mode,
                       "metadata_only", ("report_evidence_budget",), instruction_count=outcome.instruction_count,
                       limitations=("The report's evidence budget cannot hold the evidence for this function, so it has no conclusion.",))


def _written_size(value: object) -> int:
    """At least the bytes of a value as an element of a list of the report."""
    text = json.dumps(value, indent=2, sort_keys=True)
    return len(text) + 4 * text.count("\n") + 6


def _fit(findings: list[dict], room: int, reduced) -> bool:
    """Take conclusions back from the end until the findings fit; whether that was needed.

    `reduced` gives the finding at an index without its conclusion. The function
    stays in the report: a report that is too large would not be written at all.
    """
    excess = sum(map(_written_size, findings)) - room
    if excess <= 0:
        return False
    for index in range(len(findings) - 1, -1, -1):
        smaller = reduced(index)
        saved = _written_size(findings[index]) - _written_size(smaller)
        if saved > 0:
            findings[index] = smaller
            excess -= saved
        if excess <= 0:
            break
    return True


def audit_path(path: Path | str, *, requested_arch: str = "auto", limits: Limits = Limits(), include_path: bool = False, include_function_fingerprints: bool = False) -> dict:
    input_path = resolve_input(path)
    try:
        if input_path.stat().st_size > limits.max_file_bytes:
            raise InputError("file_size_limit", f"Input exceeds the {limits.max_file_bytes} byte limit")
        with input_path.open("rb") as handle:
            data = handle.read(limits.max_file_bytes + 1)
    except OSError as exc:
        raise InputError("unreadable_input", f"Cannot read input: {exc}") from exc
    if len(data) > limits.max_file_bytes:
        raise InputError("file_size_limit", "Input grew beyond the configured size limit while reading")
    image = parse_macho(data, str(input_path), limits, requested_arch)
    table = parse_compact_unwind(image, limits)
    audit = WholeFunctionAudit(image, table, limits)
    starts = [entry.start for entry in table.entries]
    findings: list[dict] = []
    outcomes: list[AuditResult] = []
    range_entries: list = []
    issues = list(image.issues) + list(table.issues)
    remaining_evidence = limits.max_total_evidence
    evidence_budget_exhausted = False

    def describe(function, entry, outcome) -> dict:
        stable_key = f"{REPORT_SCHEMA_VERSION}:{ANALYSIS_MODEL_VERSION}:{image.slice_sha256}:{image.architecture}:{function.start:x}:{function.end:x}"
        finding = {
            "id": "airsf-" + hashlib.sha256(stable_key.encode()).hexdigest(),
            "function": {"name": function.name, "address": hex(function.start), "end_address": hex(function.end), "image_offset": hex(function.start - image.preferred_base), "size": function.size, "boundary_source": function.boundary_source},
            "verdict": outcome.verdict,
            "coverage": outcome.coverage,
            "mode": outcome.mode,
            "encoding": f"0x{entry.encoding:08x}" if entry else None,
            "scope": outcome.scope,
            "reason_codes": list(outcome.reason_codes),
            "checked_pcs": [hex(pc) for pc in outcome.checked_pcs],
            "instruction_count": outcome.instruction_count,
            "evidence": [_serialize_evidence(e) for e in outcome.evidence],
            "limitations": list(outcome.limitations),
            "assumptions": list(outcome.assumptions),
        }
        if include_function_fingerprints:
            fingerprint = exact_body_fingerprint(image, function, outcome)
            if fingerprint is not None:
                finding['function']['body_fingerprint'] = fingerprint
        return finding

    for function in image.functions:
        ranges = table.entries[max(0, bisect_right(starts, function.start) - 1):bisect_left(starts, function.end)]
        if ranges and ranges[0].end <= function.start:
            ranges = ranges[1:]
        entry = ranges[0] if ranges and ranges[0].start <= function.start else None
        outcome = audit.result(function, entry, partial=entry is None and bool(ranges))
        if len(ranges) > 1 or ranges and entry is None:
            room = limits.max_evidence_per_function - len(outcome.evidence)
            outcome = replace(outcome, evidence=outcome.evidence + _range_evidence(function, ranges, room))
        if len(outcome.evidence) > min(remaining_evidence, limits.max_evidence_per_function):
            evidence_budget_exhausted = True
            outcome = _budget_result(outcome)
        remaining_evidence -= len(outcome.evidence)

        outcomes.append(outcome)
        range_entries.append(entry)
        findings.append(describe(function, entry, outcome))

    metadata_ranges = [{"start": hex(e.start), "end": hex(e.end), "encoding": f"0x{e.encoding:08x}", "mode": _mode(e.encoding)} for e in table.entries]
    room = MAX_REPORT_BYTES - sum(map(_written_size, metadata_ranges)) - sum(_written_size(asdict(issue)) for issue in issues) - RESERVED_BYTES
    if _fit(findings, room, lambda i: describe(image.functions[i], range_entries[i], _budget_result(outcomes[i]))):
        evidence_budget_exhausted = True

    if audit.issue is not None:
        issues.append(Issue("analysis_budget_reached", "Following the whole image needs more work than the configured limits allow; its functions are explicitly unresolved"))
    if evidence_budget_exhausted:
        issues.append(Issue("report_evidence_budget_reached", "The report has no room for the evidence of every function; the affected functions are explicitly unresolved"))
    if not image.functions:
        issues.append(Issue("no_function_boundaries", "No supported function-start source is available; metadata ranges are displayed without semantic findings"))
    counts = Counter(f["verdict"] for f in findings)
    identity = {
        "display_name": input_path.name,
        "architecture": image.architecture,
        "cpu_subtype": image.cpu_subtype,
        "uuid": image.uuid,
        "container_sha256": image.container_sha256,
        "slice_sha256": image.slice_sha256,
        "slice_offset": image.slice_offset,
        "slice_size": image.slice_size,
        "preferred_base": hex(image.preferred_base),
        "file_type": {2: "execute", 6: "dylib", 8: "bundle"}.get(image.file_type, "unknown"),
    }
    if include_path:
        identity["path"] = str(input_path)
    return {
        "schema_version": REPORT_SCHEMA_VERSION,
        "report_kind": "airs.audit",
        "generator": {"name": "AIRS", "version": __version__, "analysis_model_version": ANALYSIS_MODEL_VERSION},
        "analysis_config": {"limits": {name: getattr(limits, name) for name in APPLIED_LIMITS}},
        "image": identity,
        "summary": {"function_count": len(findings), "agreement_count": counts["agreement"], "inconsistency_count": counts["inconsistency"], "unresolved_count": counts["unresolved"], **assumption_counts(findings), "metadata_entry_count": len(table.entries), "checked_pc_count": sum(len(f["checked_pcs"]) for f in findings)},
        "issues": [{k: v for k, v in asdict(issue).items() if v is not None} for issue in issues],
        "metadata_ranges": metadata_ranges,
        "findings": findings,
        "limitations": GLOBAL_LIMITATIONS + ([
            "Exact body fingerprints preserve encoded bytes and immediates; they are optional review evidence, not source-function identity or unwind proof. Relocations may change them."
        ] if include_function_fingerprints else []),
    }
