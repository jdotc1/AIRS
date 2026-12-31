"""Names of functions that never return to their caller.

Each is declared so by its owner: in the macOS SDK headers, in the headers of the
open-source Swift runtime, or as a function of the Swift standard library whose
return type is Never. `__stack_chk_fail` has no public declaration; compilers
treat it as one that never returns. Functions that may leave by throwing are not
listed. A wrong name here would hide the code after a call, so the list is exact.
"""
from __future__ import annotations

NAMES = frozenset((
    # C library
    '_Exit', '__assert_rtn', '__stack_chk_fail', '_exit', 'abort', 'err', 'errc', 'errx', 'exit', 'longjmp',
    'pthread_exit', 'quick_exit', 'siglongjmp', 'verr', 'verrc', 'verrx',
    # libdispatch and XPC
    'dispatch_main', 'xpc_main',
    # Objective-C runtime
    'objc_exception_rethrow', 'objc_exception_throw', 'objc_terminate',
    # C++ runtime
    '_ZSt9terminatev', '__cxa_bad_cast', '__cxa_bad_typeid', '__cxa_call_terminate', '__cxa_deleted_virtual',
    '__cxa_pure_virtual', '__cxa_rethrow', '__cxa_throw', '__cxa_throw_bad_array_new_length',
    # Swift runtime
    'swift_errorInMain', 'swift_task_asyncMainDrainQueue', 'swift_unexpectedError',
    # Swift standard library
    '$sSTsSS7ElementRtzrlE1poiys5NeverOSS_xtFZ',
    '$sSTsSS7ElementRtzrlE1poiys5NeverOx_SStFZ',
    '$ss10fatalError_4file4lines5NeverOSSyXK_s12StaticStringVSutF',
    '$ss17_assertionFailure__4file4line5flagss5NeverOs12StaticStringV_A2HSus6UInt32VtF',
    '$ss17_assertionFailure__4file4line5flagss5NeverOs12StaticStringV_SSAHSus6UInt32VtF',
    '$ss17_assertionFailure__5flagss5NeverOs12StaticStringV_SSs6UInt32VtF',
    '$ss18_fatalErrorMessage__4file4line5flagss5NeverOs12StaticStringV_A2HSus6UInt32VtF',
    '$ss19preconditionFailure_4file4lines5NeverOSSyXK_s12StaticStringVSutF',
    '$ss20_preconditionFailure_4file4lines5NeverOs12StaticStringV_AGSutF',
    '$ss24unimplemented_utf8_32bit_4file4lines5NeverOSS_s12StaticStringVSutF',
    '$ss25_conditionallyUnreachables5NeverOyF',
    '$ss25_debugPreconditionFailure_4file4lines5NeverOs12StaticStringV_AGSutF',
    '$ss25_internalInvariantFailure_4file4lines5NeverOs12StaticStringV_AGSutF',
    '$ss25_unimplementedInitializer9className04initD04file4line6columns5NeverOs12StaticStringV_A2JS2utF',
    '$ss27_diagnoseUnexpectedEnumCase4types5NeverOxm_tlF',
    '$ss31_diagnoseUnavailableCodeReacheds5NeverOyF',
    '$ss32_diagnoseUnexpectedEnumCaseValue4type03rawE0s5NeverOxm_q_tr0_lF',
    '$ss50ELEMENT_TYPE_OF_SET_VIOLATES_HASHABLE_REQUIREMENTSys5NeverOypXpF',
    '$ss53KEY_TYPE_OF_DICTIONARY_VIOLATES_HASHABLE_REQUIREMENTSys5NeverOypXpF',
    '$ss9_abstract4file4lines5NeverOs12StaticStringV_SutF',
))


def never_returns(symbol: str) -> bool:
    """Whether a Mach-O symbol, with its leading underscore, is on the list."""
    return symbol.startswith('_') and symbol[1:] in NAMES
