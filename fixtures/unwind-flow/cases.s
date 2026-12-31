// Small functions for the whole-function unwind check. Written for this purpose; never run.
//
// Each `expect` line states the conclusion for the function that follows it. It was
// worked out from the instructions and the .cfi lines, not taken from the analyzer:
//
//   expect agreement [assumption ...] [leaves xN ...]
//   expect inconsistency xN|sp [assumption ...]
//   expect unresolved REASON
//
// A wrong rule is made by a .cfi line that says something the code does not do.

.section __TEXT,__text,regular,pure_instructions
.p2align 2

.macro FRAME                    // x20 at CFA-32, x19 at -24, x29 at -16, x30 at -8
    stp x20, x19, [sp, #-32]!
    stp x29, x30, [sp, #16]
    add x29, sp, #16
    .cfi_def_cfa w29, 16
    .cfi_offset w30, -8
    .cfi_offset w29, -16
.endmacro
.macro PAIR
    .cfi_offset w19, -24
    .cfi_offset w20, -32
.endmacro
.macro UNFRAME
    ldp x29, x30, [sp, #16]
    ldp x20, x19, [sp], #32
.endmacro
.macro BEGIN name
    .globl _\name
    .p2align 2
_\name:
    .cfi_startproc
.endmacro
.macro BARE name                // no .cfi lines, so the image has no rule for it
    .globl _\name
    .p2align 2
_\name:
.endmacro
.macro END
    .cfi_endproc
.endmacro

// ---- frames, calls and paths

// expect agreement
BEGIN loop_with_calls
    FRAME
    PAIR
    mov x19, x0
    mov x20, #3
1:  mov x0, x19
    bl _outside
    subs x20, x20, #1
    b.ne 1b
    cbz x19, 2f
    bl _outside
2:  UNFRAME
    ret
END

// expect agreement
BEGIN two_ways_out
    FRAME
    PAIR
    cbz x0, 1f
    bl _outside
    UNFRAME
    ret
1:  mov x19, x1
    bl _outside
    UNFRAME
    b _loop_with_calls
END

// expect agreement
BEGIN leaf_with_room
    sub sp, sp, #32
    .cfi_def_cfa_offset 32
    str x0, [sp, #8]
    ldr x1, [sp, #8]
    cbz x1, 1f
    add x0, x1, #1
1:  add sp, sp, #32
    ret
END

// expect agreement
BEGIN floating_point_saves
    stp d9, d8, [sp, #-48]!
    stp x20, x19, [sp, #16]
    stp x29, x30, [sp, #32]
    add x29, sp, #32
    .cfi_def_cfa w29, 16
    .cfi_offset w30, -8
    .cfi_offset w29, -16
    .cfi_offset w19, -24
    .cfi_offset w20, -32
    .cfi_offset b8, -40
    .cfi_offset b9, -48
    fmov d8, d0
    bl _outside
    fmov d9, d0
    bl _outside
    ldp x29, x30, [sp, #32]
    ldp x20, x19, [sp, #16]
    ldp d9, d8, [sp], #48
    ret
END

// One register saved alone: no compact encoding exists, so the rule is a DWARF record.
// expect agreement
BEGIN dwarf_rule
    str x23, [sp, #-48]!
    stp x20, x19, [sp, #16]
    stp x29, x30, [sp, #32]
    add x29, sp, #32
    .cfi_def_cfa w29, 16
    .cfi_offset w30, -8
    .cfi_offset w29, -16
    .cfi_offset w19, -24
    .cfi_offset w20, -32
    .cfi_offset w23, -48
    mov x23, x0
    bl _outside
    mov x0, x23
    ldp x29, x30, [sp, #32]
    ldp x20, x19, [sp, #16]
    ldr x23, [sp], #48
    ret
END

// ---- code that never comes back

// expect agreement
BEGIN ends_in_abort
    FRAME
    PAIR
    bl _outside
    bl _abort
END

// The words after the call would unbalance the stack if they were reached.
// expect agreement
BEGIN ends_in_a_function_that_aborts
    FRAME
    PAIR
    bl _outside
    bl _ends_in_abort
    add sp, sp, #64
    bl _outside
    ret
END

// ---- what a conclusion may rest on

// The address in x1 could be that of a saved register.
// expect agreement saved_slots_not_overwritten
BEGIN stores_through_a_pointer
    FRAME
    PAIR
    mov x19, #0
    str x0, [x1]
    bl _outside
    UNFRAME
    ret
END

// The called function gets the address of this frame.
// expect agreement saved_slots_not_overwritten
BEGIN gives_its_frame_away
    FRAME
    PAIR
    sub x0, x29, #32
    bl _outside
    bl _outside
    UNFRAME
    ret
END

// expect agreement run_time_stack_space saved_slots_not_overwritten
BEGIN room_sized_at_run_time
    FRAME
    PAIR
    sub x8, sp, x0
    mov sp, x8
    mov x0, x8
    bl _outside
    bl _outside
    sub sp, x29, #16
    UNFRAME
    ret
END

// Without other .cfi lines the rule is: the stack pointer has not moved.
// expect agreement
BEGIN writes_above_its_stack
    str x0, [sp, #8]
    ret
END

// Its frame has no room for arguments, so the callee writes to where x19 is saved.
// expect unresolved unknown_recovery_value
BEGIN calls_one_that_writes_above
    FRAME
    PAIR
    bl _writes_above_its_stack
    bl _outside
    UNFRAME
    ret
END

// Here the callee writes to the 16 bytes left for its arguments.
// expect agreement
BEGIN leaves_room_for_arguments
    FRAME
    PAIR
    sub sp, sp, #16
    bl _writes_above_its_stack
    bl _outside
    add sp, sp, #16
    UNFRAME
    ret
END

// It does not restore x23 itself, so no rule could.
// expect unresolved register_not_given_back
BEGIN loses_x23
    mov x23, x0
    ret
END

// expect unresolved no_rule
BARE has_no_rule
    add x0, x0, #1
    ret

// expect unresolved unknown_recovery_value
BEGIN calls_one_that_loses_x23
    FRAME
    PAIR
    bl _loses_x23
    bl _outside
    UNFRAME
    ret
END

// The same call, through a pointer whose value is known.
// expect unresolved unknown_recovery_value
BEGIN calls_it_through_a_known_pointer
    FRAME
    PAIR
    adrp x8, _loses_x23@PAGE
    add x8, x8, _loses_x23@PAGEOFF
    blr x8
    bl _outside
    UNFRAME
    ret
END

// expect agreement
BEGIN jumps_to_the_one_that_loses_x23
    .cfi_def_cfa_offset 0
    adrp x16, _loses_x23@PAGE
    add x16, x16, _loses_x23@PAGEOFF
    br x16
END

// expect unresolved unknown_recovery_value
BEGIN calls_the_one_that_jumps_there
    FRAME
    PAIR
    bl _jumps_to_the_one_that_loses_x23
    bl _outside
    UNFRAME
    ret
END

// The function it calls jumps to an address that is not known, with x19 changed.
// expect agreement callee_keeps_registers
BEGIN calls_one_that_was_not_followed
    stp x29, x30, [sp, #-16]!
    mov x29, sp
    .cfi_def_cfa w29, 16
    .cfi_offset w30, -8
    .cfi_offset w29, -16
    bl _jumps_out_without_giving_x19_back
    bl _outside
    ldp x29, x30, [sp], #16
    ret
END

// So whether that one gives x19 back is not certain either.
// expect agreement callee_keeps_registers
BEGIN calls_the_caller_of_that_one
    FRAME
    PAIR
    bl _calls_one_that_was_not_followed
    bl _outside
    UNFRAME
    ret
END

// The function it calls gives x19 back, if its write through x1 did not hit the saved value.
// expect agreement callee_keeps_registers
BEGIN calls_one_that_rests_on_its_slots
    stp x29, x30, [sp, #-16]!
    mov x29, sp
    .cfi_def_cfa w29, 16
    .cfi_offset w30, -8
    .cfi_offset w29, -16
    bl _stores_through_a_pointer
    bl _outside
    ldp x29, x30, [sp], #16
    ret
END

// The rule leaves out x19. That the function gives it back rests on the same thing.
// expect inconsistency x19 saved_slots_not_overwritten
BEGIN gives_x19_back_after_a_write
    FRAME
    mov x19, #5
    str x1, [x2]
    bl _outside
    UNFRAME
    ret
END

// The number read back is 1 only if the write did not change it. Otherwise x19 is 5 at the call.
// expect agreement saved_slots_not_overwritten
BEGIN branch_on_a_number_read_back
    FRAME
    sub sp, sp, #16
    mov x8, #1
    str x8, [sp, #8]
    cbz x0, 1f
    str x1, [x2]
    ldr x9, [sp, #8]
    cbnz x9, 2f
    mov x19, #5
1:  bl _outside
2:  add sp, sp, #16
    UNFRAME
    ret
END

// ---- known numbers

// 4 / 2 is 2, which is not the caller's x19, and the rule says that x19 is unchanged.
// expect inconsistency x19
BEGIN keeps_a_known_result
    FRAME
    mov x8, #4
    mov x9, #2
    udiv x19, x8, x9
    bl _outside
    UNFRAME
    ret
END

// expect unresolved unknown_recovery_value
BEGIN keeps_an_unknown_result
    FRAME
    mov x9, #2
    udiv x19, x0, x9
    bl _outside
    UNFRAME
    ret
END

// 1 is not zero, so the branch is never taken and x19 is 5 at the call.
// expect inconsistency x19 point_is_reached
BEGIN branch_on_a_known_number
    FRAME
    mov x8, #1
    cbz x8, 1f
    mov x19, #5
1:  bl _outside
    UNFRAME
    ret
END

// Bit 1 of 2 is set, so the branch is always taken and x19 is still the caller's.
// expect agreement
BEGIN branch_on_a_known_bit
    FRAME
    mov x8, #2
    tbnz x8, #1, 1f
    mov x19, #5
1:  bl _outside
    UNFRAME
    ret
END

// expect unresolved unknown_recovery_value
BEGIN branch_on_an_unknown_value
    FRAME
    cbz x0, 1f
    mov x19, #5
1:  bl _outside
    UNFRAME
    ret
END

// ---- what is written where

// The load fills the other half of v8, so d8 is not the caller's again.
// expect unresolved unknown_recovery_value
BEGIN loads_the_other_half
    FRAME
    PAIR
    sub sp, sp, #16
    str d8, [sp]
    fmov d8, x0
    ld1 {v8.d}[1], [sp]
    bl _outside
    add sp, sp, #16
    UNFRAME
    ret
END

// ld2 deals the words out in turn: d8 gets the first and the third.
// expect unresolved unknown_recovery_value
BEGIN loads_in_turn
    FRAME
    PAIR
    sub sp, sp, #16
    stp d8, d9, [sp]
    fmov d8, x0
    ld2 {v8.2s, v9.2s}, [sp]
    bl _outside
    add sp, sp, #16
    UNFRAME
    ret
END

// The rule says that d8 is where the other half of v8 was stored.
// expect unresolved unknown_recovery_value
BEGIN stores_the_other_half
    FRAME
    PAIR
    sub sp, sp, #16
    st1 {v8.d}[1], [sp]
    .cfi_offset b8, -48
    fmov d8, x0
    bl _outside
    add sp, sp, #16
    UNFRAME
    ret
END

// It writes above its own stack pointer, into the frame of its caller's caller.
// expect agreement
BEGIN writes_far_up
    str xzr, [sp, #24]
    ret
END

// expect agreement
BEGIN calls_one_that_writes_far_up
    stp x29, x30, [sp, #-16]!
    mov x29, sp
    .cfi_def_cfa w29, 16
    .cfi_offset w30, -8
    .cfi_offset w29, -16
    bl _writes_far_up
    ldp x29, x30, [sp], #16
    ret
END

// expect unresolved unknown_recovery_value
BEGIN has_its_frame_overwritten
    FRAME
    PAIR
    bl _calls_one_that_writes_far_up
    bl _outside
    UNFRAME
    ret
END

// 0 plus a stack address is a stack address.
// expect agreement saved_slots_not_overwritten
BEGIN writes_at_number_plus_stack
    FRAME
    PAIR
    mov x9, #0
    mov x10, sp
    str xzr, [x9, x10]
    bl _outside
    UNFRAME
    ret
END

// ---- the body of a function without calls

// While x20 is on the stack, the stack pointer is 16 bytes lower than the rule says.
// expect inconsistency sp point_is_reached
BEGIN stack_deeper_for_a_while
    sub sp, sp, #16
    .cfi_def_cfa_offset 16
    str x19, [sp, #8]
    .cfi_offset w19, -8
    cbz x0, 1f
    str x20, [sp, #-16]!
    mov x20, x0
    add x0, x20, #1
    ldr x20, [sp], #16
1:  ldr x19, [sp, #8]
    add sp, sp, #16
    ret
END

// The rule starts from x29, which holds something else for a while.
// expect unresolved unknown_recovery_value
BEGIN frame_pointer_used_for_a_while
    stp x29, x30, [sp, #-16]!
    mov x29, sp
    .cfi_def_cfa w29, 16
    .cfi_offset w30, -8
    .cfi_offset w29, -16
    cbz x0, 1f
    mov x29, x0
    ldr x0, [x29]
    mov x29, sp
1:  ldp x29, x30, [sp], #16
    ret
END

// It never leaves again, so nothing after the change is tear-down.
// expect unresolved unknown_recovery_value
BEGIN frame_pointer_used_until_a_trap
    stp x29, x30, [sp, #-16]!
    mov x29, sp
    .cfi_def_cfa w29, 16
    .cfi_offset w30, -8
    .cfi_offset w29, -16
    cbz x0, 1f
    mov x29, x0
    str xzr, [x29]
    brk #1
1:  ldp x29, x30, [sp], #16
    ret
END

// ---- branches through a register

// Not a tail call: x19 is not given back, and the address is a label of the function.
// expect unresolved branch_target_not_known
BEGIN jumps_back_inside
    cbz x0, 1f
    mov x19, x1
    adr x9, 1f
    br x9
1:  stp x29, x30, [sp, #-16]!
    mov x29, sp
    .cfi_def_cfa w29, 16
    .cfi_offset w30, -8
    .cfi_offset w29, -16
    bl _outside
    ldp x29, x30, [sp], #16
    ret
END

// expect unresolved branch_target_not_known
BEGIN jumps_out_without_giving_x19_back
    mov x19, x1
    ldr x9, [x0]
    br x9
END

// The address is known here, and everything is given back.
// expect agreement
BEGIN jumps_to_a_known_function
    adrp x9, _leaf_with_room@PAGE
    add x9, x9, _leaf_with_room@PAGEOFF
    br x9
END

// ---- jump tables

// Three entries, checked. The bytes after them would lead into the middle of nowhere.
// expect agreement
BEGIN table_with_a_check
    FRAME
    PAIR
    mov w8, w0
    cmp w8, #2
    b.hi 9f
    adrp x9, Lchecked@PAGE
    add x9, x9, Lchecked@PAGEOFF
    adr x10, Lchecked_base
    ldrb w11, [x9, x8]
    add x10, x10, x11, lsl #2
    br x10
Lchecked_base:
    bl _outside
    b 9f
Lchecked_1:
    mov x19, #1
    bl _outside
    b 9f
Lchecked_2:
    mov x20, #2
    bl _outside
9:  UNFRAME
    ret
END

// No check. The next table begins where this one ends.
// expect agreement
BEGIN table_without_a_check
    FRAME
    PAIR
    mov w8, w0
    adrp x9, Lunchecked@PAGE
    add x9, x9, Lunchecked@PAGEOFF
    adr x10, Lunchecked_base
    ldrsw x11, [x9, x8, lsl #2]
    add x10, x10, x11
    br x10
Lunchecked_base:
    bl _outside
    b 9f
Lunchecked_1:
    mov x19, #1
    bl _outside
9:  UNFRAME
    ret
END

// The third of three entries leads out of the function.
// expect unresolved branch_target_not_known
BEGIN table_leading_out
    FRAME
    PAIR
    mov w8, w0
    cmp w8, #2
    b.hi 9f
    adrp x9, Lleading_out@PAGE
    add x9, x9, Lleading_out@PAGEOFF
    adr x10, Lout_base
    ldrsw x11, [x9, x8, lsl #2]
    add x10, x10, x11
    br x10
Lout_base:
    bl _outside
    b 9f
Lout_1:
    bl _outside
9:  UNFRAME
    ret
END

// One way into the middle brings an index that was not checked.
// expect unresolved branch_target_not_known
BEGIN table_entered_after_the_check
    FRAME
    PAIR
    mov w8, w0
    adrp x9, Lentered@PAGE
    add x9, x9, Lentered@PAGEOFF
    adr x10, Lentered_base
    cbnz x1, 1f
    cmp w8, #1
    b.hi 9f
1:  ldrsw x11, [x9, x8, lsl #2]
    add x10, x10, x11
    br x10
Lentered_base:
    bl _outside
    b 9f
Lentered_1:
    mov x19, #1
    bl _outside
9:  UNFRAME
    ret
END

// The call returns another index than the one that was checked.
// expect unresolved branch_target_not_known
BEGIN table_index_from_a_call
    FRAME
    PAIR
    cmp x0, #0
    b.hi 9f
    bl _outside
    adrp x8, Lentered@PAGE
    add x8, x8, Lentered@PAGEOFF
    ldrsw x10, [x8, x0, lsl #2]
    adr x9, 1f
    add x9, x9, x10
    br x9
1:  bl _outside
9:  UNFRAME
    ret
END

// All its code is reached another way, but one entry of the table leads out.
// expect unresolved branch_target_not_known
BEGIN table_leading_out_with_no_code_left_over
    .cfi_def_cfa_offset 0
    cbz x1, 1f
    cmp x0, #1
    b.hi 1f
    adrp x8, Lone_out@PAGE
    add x8, x8, Lone_out@PAGEOFF
    ldrsw x10, [x8, x0, lsl #2]
    adr x9, 1f
    add x9, x9, x10
    br x9
1:  add x0, x0, #1
    ret
END

// One of two tables is read, and only one of them is seen in the straight code.
// expect unresolved branch_target_not_known
BEGIN one_of_two_tables
    FRAME
    PAIR
    mov w8, w0
    adrp x9, Lentered@PAGE
    add x9, x9, Lentered@PAGEOFF
    cbnz x1, 1f
    adrp x9, Lsecond@PAGE
    add x9, x9, Lsecond@PAGEOFF
1:  adr x10, Lsecond_base
    cmp w8, #1
    b.hi 9f
    ldrsw x11, [x9, x8, lsl #2]
    add x10, x10, x11
    br x10
Lsecond_base:
    bl _outside
    b 9f
Lsecond_1:
    mov x19, #1
    bl _outside
9:  UNFRAME
    ret
END

// ---- Swift's registers

// expect agreement leaves x20 x22
BEGIN async_function
    orr x29, x29, #0x1000000000000000
    sub sp, sp, #32
    stp x29, x30, [sp, #16]
    str x22, [sp, #8]
    add x29, sp, #16
    .cfi_def_cfa w29, 16
    .cfi_offset w30, -8
    .cfi_offset w29, -16
    mov x20, x0
    bl _outside
    mov x22, x0
    bl _outside
    ldp x29, x30, [sp, #16]
    and x29, x29, #0xefffffffffffffff
    add sp, sp, #32
    ldr x1, [x22, #8]
    br x1
END

// It leaves 16 bytes of arguments for the function it continues in.
// expect agreement leaves x20
BEGIN async_function_passing_arguments
    orr x29, x29, #0x1000000000000000
    sub sp, sp, #48
    stp x29, x30, [sp, #32]
    str x22, [sp, #24]
    add x29, sp, #32
    .cfi_def_cfa w29, 16
    .cfi_offset w30, -8
    .cfi_offset w29, -16
    mov x20, x0
    bl _outside
    ldp x29, x30, [sp, #32]
    and x29, x29, #0xefffffffffffffff
    str x0, [sp, #32]
    ldr x1, [x22, #8]
    add sp, sp, #32
    br x1
END

// The same without the mark on x29.
// expect unresolved unknown_recovery_value
BEGIN async_function_without_its_mark
    sub sp, sp, #32
    stp x29, x30, [sp, #16]
    str x22, [sp, #8]
    add x29, sp, #16
    .cfi_def_cfa w29, 16
    .cfi_offset w30, -8
    .cfi_offset w29, -16
    mov x20, x0
    bl _outside
    mov x22, x0
    bl _outside
    ldp x29, x30, [sp, #16]
    add sp, sp, #32
    ldr x1, [x22, #8]
    br x1
END

// expect agreement leaves x20
BEGIN async_resume
    .cfi_def_cfa_offset 0
    ldr x0, [x22, #8]
    mov x20, #0
    br x0
END

// x22 + 16 is not where the function to resume is kept.
// expect unresolved register_not_given_back
BEGIN not_an_async_resume
    .cfi_def_cfa_offset 0
    ldr x0, [x22, #16]
    mov x20, #0
    br x0
END

// No caller is seen to look at x21, so that it is an error is taken as given.
// expect agreement swift_error_register leaves x21
BEGIN returns_an_error
    FRAME
    PAIR
    bl _outside
    mov x21, x0
    bl _outside
    UNFRAME
    ret
END

// expect agreement leaves x21
BEGIN error_seen_by_a_caller
    FRAME
    PAIR
    mov x19, x21
    mov x21, #0
    bl _outside
    mov x21, x19
    UNFRAME
    ret
END

// expect agreement
BEGIN looks_at_the_error
    stp x22, x21, [sp, #-48]!
    stp x20, x19, [sp, #16]
    stp x29, x30, [sp, #32]
    add x29, sp, #32
    .cfi_def_cfa w29, 16
    .cfi_offset w30, -8
    .cfi_offset w29, -16
    .cfi_offset w19, -24
    .cfi_offset w20, -32
    .cfi_offset w21, -40
    .cfi_offset w22, -48
    mov x21, #0
    bl _error_seen_by_a_caller
    cbnz x21, 1f
    bl _outside
1:  ldp x29, x30, [sp, #32]
    ldp x20, x19, [sp, #16]
    ldp x22, x21, [sp], #48
    ret
END

// expect agreement swift_error_register leaves x21
BEGIN changes_x21
    FRAME
    PAIR
    mov x21, x0
    bl _outside
    UNFRAME
    ret
END

// It tests x21 after the call too, but had put a value of its own there. That shows no error.
// expect agreement
BEGIN looks_at_its_own_value
    stp x22, x21, [sp, #-32]!
    stp x29, x30, [sp, #16]
    add x29, sp, #16
    .cfi_def_cfa w29, 16
    .cfi_offset w30, -8
    .cfi_offset w29, -16
    .cfi_offset w21, -24
    .cfi_offset w22, -32
    mov x21, x1
    bl _changes_x21
    cbz x21, 1f
    bl _outside
1:  ldp x29, x30, [sp, #16]
    ldp x22, x21, [sp], #32
    ret
END

// expect agreement swift_error_register leaves x21
BEGIN error_register_put_back
    FRAME
    PAIR
    mov x19, x21
    mov x21, #0
    bl _outside
    mov x21, x19
    UNFRAME
    ret
END

// It saves x21 with the others, so the rule had to say where.
// expect inconsistency x21
BEGIN error_register_saved_but_not_in_the_rule
    stp x22, x21, [sp, #-48]!
    stp x20, x19, [sp, #16]
    stp x29, x30, [sp, #32]
    add x29, sp, #32
    .cfi_def_cfa w29, 16
    .cfi_offset w30, -8
    .cfi_offset w29, -16
    .cfi_offset w19, -24
    .cfi_offset w20, -32
    mov x21, #0
    bl _outside
    ldp x29, x30, [sp, #32]
    ldp x20, x19, [sp, #16]
    ldp x22, x21, [sp], #48
    ret
END

// The same, with a way out before the frame is made.
// expect inconsistency x21 point_is_reached
BEGIN error_register_saved_after_an_early_return
    cbz x0, 1f
    stp x22, x21, [sp, #-48]!
    stp x20, x19, [sp, #16]
    stp x29, x30, [sp, #32]
    add x29, sp, #32
    .cfi_def_cfa w29, 16
    .cfi_offset w30, -8
    .cfi_offset w29, -16
    .cfi_offset w19, -24
    .cfi_offset w20, -32
    mov x21, #0
    bl _outside
    ldp x29, x30, [sp, #32]
    ldp x20, x19, [sp, #16]
    ldp x22, x21, [sp], #48
1:  ret
END

// Saved alone, but before the frame is complete.
// expect inconsistency x21 point_is_reached
BEGIN error_register_saved_alone
    cbz x0, 1f
    sub sp, sp, #48
    stp x20, x19, [sp, #16]
    str x21, [sp, #8]
    stp x29, x30, [sp, #32]
    add x29, sp, #32
    .cfi_def_cfa w29, 16
    .cfi_offset w30, -8
    .cfi_offset w29, -16
    .cfi_offset w19, -24
    .cfi_offset w20, -32
    mov x21, #0
    bl _outside
    ldp x29, x30, [sp, #32]
    ldr x21, [sp, #8]
    ldp x20, x19, [sp, #16]
    add sp, sp, #48
1:  ret
END

// A copy for the function's own use, put away after the frame is complete.
// expect agreement swift_error_register leaves x21
BEGIN error_register_kept_in_a_local
    sub sp, sp, #48
    stp x20, x19, [sp, #16]
    stp x29, x30, [sp, #32]
    add x29, sp, #32
    .cfi_def_cfa w29, 16
    .cfi_offset w30, -8
    .cfi_offset w29, -16
    .cfi_offset w19, -24
    .cfi_offset w20, -32
    str x21, [sp, #8]
    mov x21, #0
    bl _outside
    ldr x21, [sp, #8]
    ldp x29, x30, [sp, #32]
    ldp x20, x19, [sp, #16]
    add sp, sp, #48
    ret
END

// The register of the jump is the one that the load moves, not one that it loads.
// expect unresolved unknown_recovery_value
BEGIN jumps_to_its_moved_context
    .cfi_def_cfa_offset 0
    mov x20, x0
    ldr x0, [x22, #8]!
    br x22
END

// ---- wrong rules

// expect inconsistency x19
BEGIN pair_missing_from_the_rule
    FRAME
    mov x19, #0
    bl _outside
    UNFRAME
    ret
END

// expect inconsistency x19
BEGIN pair_missing_and_holding_an_argument
    FRAME
    mov x19, x0
    bl _outside
    UNFRAME
    ret
END

// The same, but what x19 holds is not known, so nothing is claimed.
// expect unresolved unknown_recovery_value
BEGIN pair_missing_and_value_unknown
    FRAME
    ldr x19, [x0]
    bl _outside
    UNFRAME
    ret
END

// expect inconsistency x19
BEGIN pair_swapped_in_the_rule
    FRAME
    .cfi_offset w19, -32
    .cfi_offset w20, -24
    bl _outside
    UNFRAME
    ret
END

// expect inconsistency sp
BEGIN wrong_stack_size
    sub sp, sp, #32
    .cfi_def_cfa_offset 48
    str x0, [sp, #8]
    ldr x0, [sp, #8]
    add sp, sp, #32
    ret
END

// expect unresolved unknown_recovery_value
BEGIN pair_in_the_rule_but_not_saved
    sub sp, sp, #32
    stp x29, x30, [sp, #16]
    add x29, sp, #16
    .cfi_def_cfa w29, 16
    .cfi_offset w30, -8
    .cfi_offset w29, -16
    .cfi_offset w19, -24
    .cfi_offset w20, -32
    bl _outside
    ldp x29, x30, [sp, #16]
    add sp, sp, #32
    ret
END

// x19 never changes, but the slot the rule names for it does.
// expect inconsistency x19
BEGIN save_slot_reused
    FRAME
    PAIR
    str x0, [sp, #8]
    bl _outside
    ldp x29, x30, [sp, #16]
    ldr x20, [sp], #32
    ret
END

// expect unresolved unknown_recovery_value
BEGIN save_slot_reused_for_an_unknown_value
    FRAME
    PAIR
    ldr x8, [x0]
    str x8, [sp, #8]
    bl _outside
    ldp x29, x30, [sp, #16]
    ldr x20, [sp], #32
    ret
END

// The rule is wrong only where one branch leads.
// expect inconsistency x19 point_is_reached
BEGIN wrong_on_one_path
    FRAME
    cbz x0, 1f
    mov x19, #0
    bl _outside
1:  UNFRAME
    ret
END

// ---- not described

// expect unresolved cfg_call_target_not_modeled
BEGIN calls_into_the_middle
    FRAME
    PAIR
    bl _entered_inside + 4
    UNFRAME
    ret
END

// expect unresolved entered_inside
BEGIN entered_inside
    .cfi_def_cfa_offset 0
    add x0, x0, #1
    add x0, x0, #2
    ret
END

// expect unresolved entered_inside
BEGIN entered_at_a_known_address
    stp x29, x30, [sp, #-16]!
    mov x29, sp
    .cfi_def_cfa w29, 16
    .cfi_offset w30, -8
    .cfi_offset w29, -16
Lknown_address:
    bl _outside
    ldp x29, x30, [sp], #16
    ret
END

// expect agreement
BEGIN jumps_to_that_address
    .cfi_def_cfa_offset 0
    adrp x9, Lknown_address@PAGE
    add x9, x9, Lknown_address@PAGEOFF
    br x9
END

// The branch does not come from a table this check can read, and code is left over.
// expect unresolved branch_target_not_known
BEGIN branch_with_code_left_over
    .cfi_def_cfa_offset 0
    ldr x8, [x0]
    br x8
    add x0, x0, #1
    ret
END

// expect agreement
BEGIN branch_to_what_the_caller_named
    .cfi_def_cfa_offset 0
    ldr x8, [x0]
    br x8
END

// No bounds check, and one of the code pieces is not in the table.
// expect unresolved branch_target_not_known
BEGIN table_that_misses_some_code
    FRAME
    PAIR
    mov w8, w0
    adrp x9, Lshort@PAGE
    add x9, x9, Lshort@PAGEOFF
    adr x10, Lshort_base
    ldrsw x11, [x9, x8, lsl #2]
    add x10, x10, x11
    br x10
Lshort_base:
    bl _outside
    b 9f
    mov x19, #1
    bl _outside
9:  UNFRAME
    ret
END

// A leaf that takes more room on one path, where the rule is 16 bytes short.
// expect inconsistency sp point_is_reached
BEGIN leaf_with_more_room_on_one_path
    sub sp, sp, #16
    .cfi_def_cfa_offset 16
    str x0, [sp, #8]
    cbz x0, 1f
    sub sp, sp, #16
    str x0, [sp]
    add sp, sp, #16
1:  add sp, sp, #16
    ret
END

// ptrue p0.b, a vector-length instruction that is not described.
// expect unresolved unsupported_instruction
BEGIN has_an_unknown_instruction
    FRAME
    PAIR
    .long 0x2518e3e0
    bl _outside
    UNFRAME
    ret
END

// expect unresolved set_up_after_branch
BEGIN frame_made_on_one_path
    .cfi_def_cfa_offset 0
    cbz x0, 1f
    sub sp, sp, #16
    str x0, [sp]
    add sp, sp, #16
1:  ret
END

.section __TEXT,__const
.p2align 2
Lchecked:
    .byte 0, (Lchecked_1 - Lchecked_base) / 4, (Lchecked_2 - Lchecked_base) / 4
    .byte 255
.p2align 2
Lunchecked:
    .long 0, Lunchecked_1 - Lunchecked_base
Lshort:
    .long 0
Lone_out:
    .long 0, 4096
Lentered:
    .long 0, Lentered_1 - Lentered_base
Lsecond:
    .long 0, Lsecond_1 - Lsecond_base
Lleading_out:
    .long 0, Lout_1 - Lout_base, _loop_with_calls - Lout_base

// An empty list of types: enough to say that the image holds Swift code.
.section __TEXT,__swift5_types
    .long 0

.subsections_via_symbols
