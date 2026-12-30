"""Small automation surface shared by people, CI and the native app."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

from . import __version__
from .bridge import make_handoff
from .diff import compare_reports
from .dsym import attach_dsym
from .coverage import coverage_inventory, validate_reason_selection
from .decode_inventory import decode_inventory_path
from .swift_error_flow import recover_swift_error_flow_path
from .swift_broad_profiles import BROAD_PROFILE, BROAD_LARGE_PROFILE, BROAD_EXTENDED_PROFILE, BROAD_IMPORTS_PROFILE, BROAD_IMPORTS_GOT_PROFILE, BROAD_EXTENDED_V2_PROFILE, BROAD_EXTENDED_V3_PROFILE, BROAD_EXTENDED_V4_PROFILE, validate_broad_options
from .swift_broad_flow import recover_swift_broad_flow_path
from .swift_broad_text import render_swift_broad_text
from .engine import audit_path, resolve_input
from .report import atomic_write, dumps, load_report, render_html
from .report_summary import summarize_report
from .report_summary_selection import validate_summary_verdicts, validate_summary_reasons, select_summary_findings
from .report_summary_text import render_summary_text
from .report_summary_limit import validate_summary_limit, limit_summary_findings
from .report_summary_ordering import validate_summary_order, order_summary_findings
from .report_summary_names import validate_summary_name, select_summary_names
from .diff_text import render_diff_text
from .coverage_text import render_coverage_text
from .swift_error_text import render_swift_error_text
from .coverage_frequency import validate_coverage_minimum_count, select_coverage_frequency
from .coverage_limit import validate_coverage_limit, limit_coverage_reasons
from .coverage_ordering import validate_coverage_order, order_coverage_reasons
from .types import InputError


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="airs", description="Bounded offline ARM64 Mach-O unwind diagnostics. A completed report is not a whole-binary pass.")
    parser.add_argument("--version", action="version", version=f"AIRS {__version__}")
    commands = parser.add_subparsers(dest="command", required=True)
    audit = commands.add_parser("audit", help="Analyze one final Mach-O file or the principal executable of a .app")
    audit.add_argument("input", type=Path)
    audit.add_argument("--arch", choices=("auto", "arm64", "arm64e"), default="auto")
    audit.add_argument("--format", choices=("json", "html"), default="json")
    audit.add_argument("--output", type=Path)
    audit.add_argument("--include-path", action="store_true", help="Include the resolved local path in the report")
    audit.add_argument("--fail-on-inconsistency", action="store_true", help="Exit 1 when supported inconsistencies are present; unresolved is still reported separately")
    audit.add_argument("--include-function-fingerprints", action="store_true",
                       help="Include bounded exact-byte body evidence for supported functions; no automatic matching")
    diff = commands.add_parser("diff", help="Compare two saved audit reports using conservative matching")
    diff.add_argument("--baseline", type=Path, required=True)
    diff.add_argument("--current", type=Path, required=True)
    diff.add_argument("--format", choices=("json", "text"), default="json")
    diff.add_argument("--output", type=Path)
    diff.add_argument("--pair", action="append", default=[], metavar="BASELINE_ID=CURRENT_ID",
                      help="Pair two saved finding IDs for review; repeat for one-to-one pairs")
    diff.add_argument("--match-exact-bodies", action="store_true",
                      help="Suggest unique remaining exact-body matches for review; imported digests are not identity proof")
    handoff = commands.add_parser("handoff", help="Export a selected finding using the proposed MacScope adapter contract")
    handoff.add_argument("--report", type=Path, required=True)
    handoff.add_argument("--finding-id", required=True)
    handoff.add_argument("--output", type=Path)
    symbols = commands.add_parser("symbols", help="Attach identity-matched dSYM line locations to a saved audit; no re-analysis")
    symbols.add_argument("--report", type=Path, required=True)
    symbols.add_argument("--dsym", type=Path, required=True)
    symbols.add_argument("--output", type=Path)
    summary = commands.add_parser("summary", help="Summarize one saved audit report without re-auditing its image")
    summary.add_argument("--report", type=Path, required=True)
    summary.add_argument("--verdict", action="append", help="Select finding detail by verdict; full source counts remain unchanged")
    summary.add_argument("--reason", action="append", help="Select finding detail containing a literal reason code (repeatable)")
    summary.add_argument("--name-contains", help="Select finding detail by literal case-sensitive function-name substring (1 to 256 UTF-8 bytes)")
    summary.add_argument("--sort", choices=("source", "verdict"), default="source", help="Keep saved order or group inconsistencies, unresolved findings, then agreements")
    summary.add_argument("--limit", type=int, help="Limit finding detail rows while retaining full source counts (0 to 200000)")
    summary.add_argument("--format", choices=("json", "text"), default="json")
    summary.add_argument("--output", type=Path)
    inventory = commands.add_parser("coverage", help="Inventory unresolved reasons in saved reports without re-auditing images")
    inventory.add_argument("--report", type=Path, action="append", required=True)
    inventory.add_argument("--reason", action="append", help="Select a final reason row by code (repeatable; at most 32 codes)")
    inventory.add_argument("--minimum-count", type=int, help="Select reason detail occurring at least this many times in supplied saved reports (positive integer)")
    inventory.add_argument("--sort", choices=("count", "reason"), default="count", help="Rank reason rows by count or order literal reason codes before limiting")
    inventory.add_argument("--limit", type=int, help="Limit ranked reason detail rows while retaining full inventory counts (0 to 200000)")
    inventory.add_argument("--format", choices=("json", "text"), default="json")
    inventory.add_argument("--output", type=Path)
    blockers = commands.add_parser("decode-blockers", help="List bounded full-function decode refusals; no semantic audit")
    blockers.add_argument("input", type=Path)
    blockers.add_argument("--arch", choices=("auto", "arm64", "arm64e"), default="auto")
    blockers.add_argument("--output", type=Path)
    swift_flow = commands.add_parser("swift-error-flow", help="Recover bounded structural synchronous Swift throwing-call return edges")
    swift_flow.add_argument("input", type=Path)
    swift_flow.add_argument("--arch", choices=("auto", "arm64", "arm64e"), default="auto")
    swift_flow.add_argument("--output", type=Path)
    swift_flow.add_argument("--format", choices=("json", "text"), default="json")
    swift_flow.add_argument("--include-structured-presentation", action="store_true", help="Emit eligibility and structural display plans; requires regions and entry validation")
    swift_flow.add_argument("--validate-region-entries", action="store_true", help="Check caller-local direct entries; requires --include-error-regions")
    swift_flow.add_argument("--include-error-regions", action="store_true", help="Describe bounded structural error intervals; calls remain opaque")
    swift_flow.add_argument("--include-swift-methods", action="store_true", help="Admit qualified concrete struct methods under the v38 profile")
    swift_flow.add_argument("--include-outcome-witnesses", action="store_true", help="Build byte-validated structural witnesses; requires regions, entry validation and structured presentation")
    swift_flow.add_argument("--swift-profile", choices=(BROAD_PROFILE,BROAD_LARGE_PROFILE,BROAD_EXTENDED_PROFILE,BROAD_IMPORTS_PROFILE,BROAD_IMPORTS_GOT_PROFILE,BROAD_EXTENDED_V2_PROFILE,BROAD_EXTENDED_V3_PROFILE,BROAD_EXTENDED_V4_PROFILE), default=None,
                            help="Select a bounded broad profile; requires outcome witnesses and all region/entry/presentation flags")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        if sys.version_info < (3, 11):
            raise InputError("python_version", "AIRS requires Python 3.11 or later")
        if args.command == "audit":
            source = resolve_input(args.input)
            report = audit_path(source, requested_arch=args.arch, include_path=args.include_path,
                                include_function_fingerprints=args.include_function_fingerprints)
            output = render_html(report) if args.format == "html" else dumps(report)
            protected = (source, args.input)
            exit_code = 1 if args.fail_on_inconsistency and report["summary"]["inconsistency_count"] else 0
        elif args.command == "swift-error-flow":
            if args.swift_profile in (BROAD_PROFILE,BROAD_LARGE_PROFILE,BROAD_EXTENDED_PROFILE,BROAD_IMPORTS_PROFILE,BROAD_IMPORTS_GOT_PROFILE,BROAD_EXTENDED_V2_PROFILE,BROAD_EXTENDED_V3_PROFILE,BROAD_EXTENDED_V4_PROFILE):
                validate_broad_options(include_outcome_witnesses=args.include_outcome_witnesses,
                                       include_error_regions=args.include_error_regions,
                                       validate_region_entries=args.validate_region_entries,
                                       include_structured_presentation=args.include_structured_presentation,
                                       include_swift_methods=args.include_swift_methods)
            if args.include_outcome_witnesses and not (args.include_error_regions and args.validate_region_entries and args.include_structured_presentation):
                raise InputError("swift_witness_options", "Outcome witnesses require --include-error-regions, --validate-region-entries and --include-structured-presentation")
            if args.format == "text" and not args.include_structured_presentation:
                raise InputError("swift_text_options", "Swift text requires --include-structured-presentation and its region/entry prerequisites")
            source = resolve_input(args.input)
            if args.swift_profile in (BROAD_PROFILE,BROAD_LARGE_PROFILE,BROAD_EXTENDED_PROFILE,BROAD_IMPORTS_PROFILE,BROAD_IMPORTS_GOT_PROFILE,BROAD_EXTENDED_V2_PROFILE,BROAD_EXTENDED_V3_PROFILE,BROAD_EXTENDED_V4_PROFILE):
                report = recover_swift_broad_flow_path(source, requested_arch=args.arch, **({'profile': args.swift_profile} if args.swift_profile != BROAD_PROFILE else {}))
            else:
                report = recover_swift_error_flow_path(source, requested_arch=args.arch, include_error_regions=args.include_error_regions, validate_region_entries=args.validate_region_entries, include_structured_presentation=args.include_structured_presentation, include_swift_methods=args.include_swift_methods, include_outcome_witnesses=args.include_outcome_witnesses)
            renderer = render_swift_broad_text if args.swift_profile in (BROAD_PROFILE,BROAD_LARGE_PROFILE,BROAD_EXTENDED_PROFILE,BROAD_IMPORTS_PROFILE,BROAD_IMPORTS_GOT_PROFILE,BROAD_EXTENDED_V2_PROFILE,BROAD_EXTENDED_V3_PROFILE,BROAD_EXTENDED_V4_PROFILE) else render_swift_error_text
            output, protected = (renderer(report) if args.format == "text" else dumps(report)), (source, args.input)
            exit_code = 0 if report["word_scan_complete"] and report["call_details_complete"] and report.get("outcome_witnesses_complete", True) else 1
        elif args.command == "decode-blockers":
            source = resolve_input(args.input)
            report = decode_inventory_path(source, requested_arch=args.arch)
            output, protected, exit_code = dumps(report), (source, args.input), (0 if report["status"] == "complete" else 1)
        elif args.command == "diff":
            report = compare_reports(load_report(args.baseline), load_report(args.current),
                                     manual_pairs=[value.split("=") for value in args.pair],
                                     match_exact_bodies=args.match_exact_bodies)
            output, protected, exit_code = (render_diff_text(report) if args.format == "text" else dumps(report)), (args.baseline, args.current), 0
        elif args.command == "symbols":
            report = attach_dsym(load_report(args.report), args.dsym)
            output, protected, exit_code = dumps(report), (args.report, args.dsym), 0
        elif args.command == "summary":
            requested = validate_summary_verdicts(args.verdict)
            reasons = validate_summary_reasons(args.reason)
            limit = validate_summary_limit(args.limit)
            order = validate_summary_order(args.sort)
            name_query = validate_summary_name(args.name_contains)
            report = summarize_report(load_report(args.report))
            if requested is not None or reasons is not None:
                report = select_summary_findings(report, requested, reason_codes=reasons)
            if name_query is not None:
                report = select_summary_names(report, name_query)
            if order != "source":
                report = order_summary_findings(report, order)
            if limit is not None:
                report = limit_summary_findings(report, limit)
            output, protected, exit_code = (render_summary_text(report) if args.format == "text" else dumps(report)), (args.report,), 0
        elif args.command == "coverage":
            selected_reasons = validate_reason_selection(args.reason)
            reason_limit = validate_coverage_limit(args.limit)
            reason_order = validate_coverage_order(args.sort)
            minimum_count = validate_coverage_minimum_count(args.minimum_count)
            if len(args.report) > 128:
                raise InputError("inventory_limit", "At most 128 reports may be inventoried")
            combined_size = 0
            for path in args.report:
                try:
                    combined_size += path.stat().st_size
                except OSError:
                    pass  # load_report names the bad file with the same error as other commands.
            if combined_size > 128 * 1024 * 1024:
                raise InputError("inventory_limit", "Combined saved reports exceed 128 MiB")
            report = coverage_inventory([load_report(path) for path in args.report], reason_codes=selected_reasons)
            if minimum_count is not None:
                report = select_coverage_frequency(report, minimum_count)
            if reason_order != "count":
                report = order_coverage_reasons(report, reason_order)
            if reason_limit is not None:
                report = limit_coverage_reasons(report, reason_limit)
            output, protected, exit_code = (render_coverage_text(report) if args.format == "text" else dumps(report)), tuple(args.report), 0
        else:
            report = make_handoff(load_report(args.report), args.finding_id)
            output, protected, exit_code = dumps(report), (args.report,), 0
        if args.output is None:
            sys.stdout.write(output)
        else:
            atomic_write(args.output, output, protected=protected)
            print(json.dumps({"written": str(args.output), "report_kind": report.get("report_kind", report.get("model_version"))}, ensure_ascii=True))
        return exit_code
    except InputError as exc:
        error = {"code": exc.code, "message": str(exc)}
        if exc.offset is not None:
            error["offset"] = exc.offset
        print(json.dumps({"error": error}, ensure_ascii=True), file=sys.stderr)
        return 2
    except BrokenPipeError:
        return 2
    except Exception as exc:
        print(json.dumps({"error": {"code": "internal_error", "message": f"{type(exc).__name__}: {exc}"}}, ensure_ascii=True), file=sys.stderr)
        return 3


if __name__ == "__main__":
    raise SystemExit(main())
