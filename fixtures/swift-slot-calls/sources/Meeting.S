// Two 32-bit words of read-only data that lead into functions of Meeting.swift behind their start, as chance words of
// large images do. §5.5 then does not read those functions, and the joined word of §3 alone proves their calls.
// The third such function, the one that stores an enum tag, gets no word and is read by §5.5.
// The first place is counted back from a function of the module that other files can name, because the witness itself
// cannot be named. The distances are those of the compiled code; the truth and the expected rows show a wrong one.
#if __has_feature(ptrauth_calls)
#define TAG_BEFORE_ACCESSOR 0x424
#else
#define TAG_BEFORE_ACCESSOR 0x2ac
#endif

    .section __TEXT,__const
    .p2align 2
    .private_extern _meeting_chance_words
    .globl _meeting_chance_words
    .no_dead_strip _meeting_chance_words
_meeting_chance_words:
    // Into the reader of the enum tag of Record.
    .long (_$s7Meeting3BoxCMa - TAG_BEFORE_ACCESSOR) - .
    // Into identifiers(_:_:).
    .long (_$s7Meeting11identifiersySbAA3BoxCSg_ADtF + 8) - .
