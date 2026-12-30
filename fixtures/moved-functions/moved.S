// Owned ARM64 assembly for the moved-function comparison. It is built twice:
// AIRS_GROWN adds functions in front of the others, and one between a branch
// and its target. Both images are inspected as data and are never executed.

.macro FRAME_OPEN
    .cfi_startproc
    stp x29, x30, [sp, #-16]!
    mov x29, sp
    .cfi_def_cfa w29, 16
    .cfi_offset w30, -8
    .cfi_offset w29, -16
.endm

.macro FRAME_CLOSE
    ldp x29, x30, [sp], #16
    ret
    .cfi_endproc
.endm

// Saves x30 without a frame record, which compact unwind cannot describe.
.macro LINK_OPEN
    .cfi_startproc
    sub sp, sp, #32
    .cfi_def_cfa_offset 32
    str x30, [sp, #16]
    .cfi_offset w30, -16
.endm

.macro LINK_CLOSE
    ldr x30, [sp, #16]
    add sp, sp, #32
    ret
    .cfi_endproc
.endm

.macro FUNCTION name
    .p2align 2
    .globl \name
\name:
.endm

.section __TEXT,__text,regular,pure_instructions

#ifdef AIRS_GROWN
FUNCTION _airs_added_frame
    FRAME_OPEN
    bl _airs_sink
    FRAME_CLOSE

// Its table entry comes first, so later DWARF entries move within the table.
FUNCTION _airs_added_dwarf
    LINK_OPEN
    bl _airs_sink
    LINK_CLOSE
#endif

FUNCTION _airs_sink
    .cfi_startproc
    ret
    .cfi_endproc

// A frame with one call.
FUNCTION _airs_frame_call
    FRAME_OPEN
    nop
    bl _airs_sink
    FRAME_CLOSE

// A conditional branch: the call site evidence records return addresses.
FUNCTION _airs_frame_branch
    FRAME_OPEN
    cbz x0, Lframe_done
    bl _airs_sink
Lframe_done:
    FRAME_CLOSE

FUNCTION _airs_frameless
    .cfi_startproc
    sub sp, sp, #32
    .cfi_def_cfa_offset 32
    nop
    add sp, sp, #32
    ret
    .cfi_endproc

FUNCTION _airs_dwarf_call
    LINK_OPEN
    bl _airs_sink
    LINK_CLOSE

FUNCTION _airs_dwarf_branch
    LINK_OPEN
    cbz x0, Ldwarf_done
    bl _airs_sink
Ldwarf_done:
    LINK_CLOSE

// One function start with two different unwind ranges, the second DWARF.
FUNCTION _airs_split
    FRAME_OPEN
    bl _airs_sink
    FRAME_CLOSE
    LINK_OPEN
    bl _airs_sink
    LINK_CLOSE

// A refused instruction that has no branch target.
FUNCTION _airs_refused_word
    FRAME_OPEN
    mrs x0, TPIDRRO_EL0
    bl _airs_sink
    FRAME_CLOSE

// Names a data page. The grown image puts the data one page further along.
FUNCTION _airs_refused_page
    FRAME_OPEN
    adrp x0, _airs_data@PAGE
    bl _airs_sink
    FRAME_CLOSE

// A branch that leaves the function for a target whose distance changes.
FUNCTION _airs_refused_branch
    .cfi_startproc
    sub sp, sp, #16
    .cfi_def_cfa_offset 16
    cbnz x0, Lstay
    b _airs_far
Lstay:
    add sp, sp, #16
    ret
    .cfi_endproc

// A call to an imported function: its stub is not a known function entry.
FUNCTION _airs_refused_call
    FRAME_OPEN
    cbz x0, Lcall_done
    bl _abort
Lcall_done:
    FRAME_CLOSE

#ifdef AIRS_GROWN
FUNCTION _airs_added_between
    .cfi_startproc
    nop
    ret
    .cfi_endproc
#endif

FUNCTION _airs_far
    .cfi_startproc
    ret
    .cfi_endproc

.section __DATA,__data
#ifdef AIRS_GROWN
    .space 4096
#endif
.globl _airs_data
_airs_data:
    .quad 1

.subsections_via_symbols
