"""The current audit model: the whole-function unwind check as audit results."""
from __future__ import annotations

from typing import Optional

from .arm64 import Value as Known
from .audit import encoding_mode
from .cfg import _with_refusal_instruction
from .macho_stubs import attribute_import_stubs
from .types import AuditResult, Evidence, FunctionRange, InputError, Limits, MachOImage, UnwindEntry, UnwindTable
from .unwind_check import POINT_REACHED, SWIFT_ERROR, Check, Conclusion, ImageCheck, Mismatch
from .unwind_flow import CALLEE_KEEPS, MARKED, RUN_TIME_SPACE, SLOTS_KEPT, Value
from .unwind_rules import FrameTable, RuleRefusal

LIMITATIONS = (
    "The rule is compared at the listed instructions, not at every instruction of the function.",
    "Functions outside the image are taken to follow the ARM64 calling convention.",
)
REASONS = {
    'branch_target_not_known': "A branch through a register could lead to code of the function that was not followed",
    'cfg_call_target_not_modeled': "A call goes into the middle of a function",
    'empty_unwind_rule': "The metadata gives no unwind rule for this function",
    'entered_inside': "Other code branches into the middle of the function",
    'extent_mismatch': "The DWARF record does not cover exactly this function",
    'unsupported_instruction': "The effect of an instruction is not described",
    'missing_unwind_metadata': "No unwind metadata covers this function",
    'no_code': "The function does not lie in one code section of whole instructions",
    'no_record': "The __eh_frame section has no record where the rule points",
    'no_rule': "The metadata gives no unwind rule for part of this function",
    'no_supported_observation': "The function has no instruction at which the rule can be compared",
    'overlapping_records': "Another DWARF record covers part of the same range",
    'register_not_given_back': "The function does not restore a register that the rule gets wrong, so it promises its caller nothing about it",
    'release_not_clear': "Part of the frame is released before the function goes on",
    'runs_past_end': "Control runs past the end of the function",
    'set_up_after_branch': "The frame is made after a branch",
    'unknown_recovery_value': "What the rule gives back for a register is not known",
    'cfg_work_limit': "Following the function, or the image, needs more steps than the limit allows",
}


ASSUMPTIONS = {
    CALLEE_KEEPS: "Taken as given: code of the image that could not be followed, or only on an assumption, or that writes at an address that is not known, keeps what the calling convention promises",
    POINT_REACHED: "Taken as given: the instruction is reached",
    RUN_TIME_SPACE: "Taken as given: the size computed for a run-time stack allocation is not negative",
    SLOTS_KEPT: "Taken as given: a write whose address is not known, or code that got a stack address, did not overwrite the saved registers",
    SWIFT_ERROR: "Taken as given: x21 carries a Swift error out of this function, so its caller does not expect it back",
}
LEFT_OUT = "The Swift calling convention does not preserve this register here, so it is not compared"


def register_name(number: int) -> str:
    return 'SP' if number == 31 else f'x{number}' if number < 31 else f'd{number - 64}'


def value_text(value: Value) -> str:
    """A value in the words older models use, which comparisons of reports read."""
    if value is None or value[0] not in ('entry', 'stack', 'number', 'marked'):
        return 'unknown'
    if value == MARKED:
        return 'original x29 with bit 60 set'
    kind, content = value
    if kind == 'entry':
        return f'original {register_name(content)}'
    return Known('stack', displacement=content).describe() if kind == 'stack' else Known('constant', content).describe()


def _difference(code: str, message: str, mismatch: Mismatch) -> Evidence:
    name = register_name(mismatch.register)
    return Evidence(code, f"{message}: {name}", mismatch.address,
                    expected='entry SP' if name == 'SP' else f'original {name}', observed=value_text(mismatch.value))


def _basis(check: Check, conclusion: Conclusion) -> tuple[Evidence, ...]:
    """What a verdict rests on and what it leaves out."""
    if conclusion.verdict == 'unresolved':
        return ()
    return (*(Evidence('assumption', ASSUMPTIONS[name], observed=name) for name in sorted(conclusion.assumed)),
            *(Evidence('register_not_compared', LEFT_OUT, expected=register_name(number), observed=reason)
              for number, reason in sorted(check.left_out.items())))


def _evidence(check: Check, conclusion: Conclusion, function: FunctionRange) -> Evidence:
    if conclusion.verdict == 'inconsistency':
        return _difference('caller_state_mismatch', "The unwind rule gives back a wrong value", conclusion.mismatch)
    if conclusion.verdict == 'agreement':
        return Evidence('caller_state_recovered',
                        "The unwind rule gives back every register the function preserves, at every listed instruction")
    if conclusion.mismatch is not None:
        return _difference(conclusion.reason, REASONS[conclusion.reason], conclusion.mismatch)
    message = REASONS.get(conclusion.reason, "The unwind rule or record is outside this model")
    return Evidence(conclusion.reason, message, function.start if check.refused_at is None else check.refused_at)


class WholeFunctionAudit:
    """Results for the functions of one image. The image is followed once, when it is made."""

    def __init__(self, image: MachOImage, table: UnwindTable, limits: Limits):
        self._image, self._limits = image, limits
        self._checked: Optional[ImageCheck] = None
        self.issue: Optional[str] = None
        if image.architecture != 'arm64' or image.cpu_subtype not in (0, 1) \
                or not any(f.boundary_source == 'lc_function_starts' for f in image.functions):
            return
        words = sum(function.size for function in image.functions) // 4
        if words > limits.max_total_instructions:
            self.issue = 'cfg_work_limit'
            return
        frames: FrameTable | RuleRefusal | None = None
        section = image.section('__TEXT', '__eh_frame')
        if section is not None:
            try:
                frames = FrameTable(image.bytes_at(section.address, section.size), section.address)
            except RuleRefusal as refusal:
                frames = refusal
            except InputError as error:  # a zero-filled section has no bytes in the file
                frames = RuleRefusal('no_record', str(error))
        self._checked = ImageCheck(image, table.entries, attribute_import_stubs(image), frames,
                                   limits.max_total_cfg_steps)
        if self._checked.exhausted:
            self.issue = 'cfg_work_limit'

    def result(self, function: FunctionRange, entry: Optional[UnwindEntry], partial: bool = False) -> AuditResult:
        """The result for one function, given the metadata range at its start; `partial` says that only a later one exists."""
        mode = encoding_mode(entry.encoding) if entry is not None else 'unknown' if partial else 'none'
        coverage = 'unavailable' if partial else 'none' if mode == 'none' else 'dwarf_reference' if mode == 'dwarf' else 'compact'
        count = function.size // 4

        def unresolved(code: str, message: Optional[str] = None) -> AuditResult:
            return AuditResult('unresolved', coverage, mode, 'metadata_only', (code,),
                               evidence=(Evidence(code, message or REASONS[code], function.start),),
                               limitations=LIMITATIONS, instruction_count=count)

        if entry is None:
            return unresolved('no_rule' if partial else 'missing_unwind_metadata')
        if self._image.architecture == 'arm64e' or mode == 'pauth_frame':
            return unresolved('pointer_authentication_not_modeled', "ARM64e and signed return addresses are outside this model")
        if self._image.cpu_subtype not in (0, 1):
            return unresolved('unsupported_current_cpu_subtype', "The model needs ordinary ARM64, subtype 0 or 1")
        if function.boundary_source != 'lc_function_starts':
            return unresolved('untrusted_function_boundary', "The boundary source does not show where the function ends")
        if entry.encoding & 0x0fffffff == 0:
            return unresolved('empty_unwind_rule')
        if self._checked is None:
            return unresolved(self.issue)
        check = self._checked.checks[function.start]
        conclusion = check.conclude()
        if conclusion.verdict != 'unresolved' and mode == 'dwarf':
            coverage = 'dwarf_evaluated'
        reason = {'agreement': 'supported_model_agreement', 'inconsistency': 'caller_state_mismatch'}.get(
            conclusion.verdict, conclusion.reason)
        return _with_refusal_instruction(self._image, function, AuditResult(
            conclusion.verdict, coverage, mode, check.scope, (reason,),
            () if conclusion.verdict == 'unresolved' else check.addresses,
            (_evidence(check, conclusion, function), *_basis(check, conclusion)), LIMITATIONS, count, check.steps,
            tuple(sorted(conclusion.assumed))))
