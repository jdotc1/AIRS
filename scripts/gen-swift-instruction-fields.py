#!/usr/bin/env python3
"""Write tests/fixtures/swift_instruction_fields.txt: the instruction fields that llvm-objdump gives.

The tests of the Swift readers (Python and native) compare their hand-written field reads with this file, so that
they need no toolchain. This script does: it assembles a systematic set of words, disassembles them with
`llvm-objdump -M no-aliases`, and takes what each operand is (read, written, base) from the table below by
mnemonic, which states the Arm architecture's meaning and uses no code of the readers.

Each line is `word category reads writes [key=value ...]`; masks are hexadecimal, bit 31 is SP, the zero register
is not named. Categories: d data, m load or store, j direct branch, i indirect branch or return. Keys: t, l target
and literal distance; b base; wb writeback step (x: by a register); o offset; s stored registers; c the sources other than SP are those of a
computed address; f sets flags; fo only sets flags; nil makes nothing; sys MRS or MSR; ww the W register in bits 0 to 4 is written;
v the vector registers written; known a difference that stands, by the reader's name; lw, lp LDR and
LDP of W registers. A line `# name` states the mnemonic of the lines after it.
"""
from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

# The words of the named cases in the two tests.
NAMED = (0x9B1F1CA3, 0xC81F7CA3, 0xC83F1CA3, 0xC8BF7CA3, 0x483C7F9C, 0xF83E00A3, 0xF83E80A3, 0xD51BD05E,
         0x4CDE70A3, 0x4CD770A3, 0x9E42FFDE, 0x9E432D40, 0xD63F02E0, 0xD73F0917, 0xD73F0D17, 0xD63F0100,
         0x910003F7, 0xD65F03C0, 0x4F000400, 0x3DC003E0, 0x3D8003E0)
# Differences that are known and not mended: a word with this key may be answered wrongly by the named reader.
# clears_high_half answers yes when bits 0 to 4 equal the register but name none that is written: WZR, WSP, or
# the flags of CCMP, CCMN, SETF8, SETF16 and RMIF. No caller reaches it; one decoder module is to settle it.
KNOWN = 'known=high'
# The second file: what the disassembler prints, for the test of the decoder module's functions. Of every form it
# keeps words spread over the systematic set, and these, which the set lacks.
OPERANDS = Path(__file__).resolve().parents[1] / 'tests/fixtures/swift_instruction_operands.txt'
PER_FORM = 12
EXTRA = (0x10000000, 0x10000010, 0x10000030, 0x58000050, 0x58000070, 0x58000010, 0x58FFFFF0, 0xD1008000, 0xD1008108,
         0xD10083FF, 0x91000000, 0x91400421, 0xF100001F, 0x7100001F, 0x9360FC00, 0x9360FD28, 0x8B20C000,
         0x8B29C020, 0xAA0103E0, 0x2A0103E0, 0x2A1F03E0, 0x9A9F9000, 0x9A800000, 0xF9400230, 0xF9400000,
         0x92400008, 0x927CEC00, 0x927FF800, 0x320003E0, 0x3200C3E8, 0x52800000, 0xD2800000, 0x72800000,
         0xD61F0200, 0xD71F0A11, 0xD63F0A1F, 0xD65F0BFF, 0xD65F0FFF, 0xD503201F, 0xD503233F, 0x14000001,
         0x17FFFFFF, 0xDAC10900, 0xDAC11BE3, 0xB8686800, 0x38A04800, 0x78A0D800, 0xB8A0E800,
         0xCB224020, 0xCB226020, 0xEB220020, 0xCB2263E0, 0x3200C3E8,
         0xF8200400, 0xF8A00C20, 0xC85F7C20, 0xC8DFFC20, 0x48207C82, 0xB8800800, 0x99800000, 0xB8800000, 0x69400400,
         0x910003E8, 0x910003FD, 0x910043FD, 0x9100011F, 0x920003BD, 0x9240EFBD, 0x927CEC28, 0xD65F03C0,
         0xD65F0220, 0x93407C20, 0xF2E00010, 0xF2FAE0F1, 0xF8408C00, 0xF9400400, 0xA9408400, 0xA9400400,
         0xB5000015, 0xB4000015, 0xDAC103F0, 0xDAC123E0, 0xDAC143E0, 0xDAC147E0, 0xDAC11080, 0xCB020020,
         0xEB220020, 0x8A020020, 0xD50323BF,
         0x12000002, 0x9E660000, 0x1E260000, 0x4F000400, 0x6F00E400, 0xC89FFC20, 0xCB6063E0, 0xCB0203E0, 0xCB2263E0,
         0xCB2273E0, 0xB9800400, 0xB8804000, 0xB8A06800, 0x8B020020, 0x8B224020, 0x8B22C020, 0x8B22E020,
         0xF8408400, 0xF8408C00, 0xF8400000, 0xF8616800, 0xA8C10400, 0xA9C10400, 0xA9410400,
         0xC8DFFC20, 0xC89FFC21, 0xDAC10020, 0xDAC10C41, 0xDAC123E0, 0xDAC12FE1, 0xB5000040, 0xB4000040)
REGISTER = re.compile(r'\b[xw](\d+|zr)\b')


def operands_text(made):
    """`word mnemonic operands`, with a target written as its distance."""
    forms = {}
    for word, mnemonic, operands, address in made:
        if mnemonic == '<unknown>':
            continue
        if mnemonic == 'b' or mnemonic.startswith('b.') or mnemonic in ('bl', 'cbz', 'cbnz', 'tbz', 'tbnz', 'adr',
                                                                        'adrp') or re.search(r', 0x\w+$', operands):
            parts = operands.rsplit(' ', 1)
            target = int(parts[-1], 16)
            # ADRP prints the page it forms.
            distance = signed64(target - (address & ~0xFFF if mnemonic == 'adrp' else address))
            operands = ' '.join(parts[:-1] + ['.%+d' % distance])
        text = ('%08x %s %s' % (word, mnemonic, operands)).rstrip()
        forms.setdefault((mnemonic, REGISTER.sub('r', re.sub(r'[+-]?(0x)?\b\d+\b', '#', operands))), []).append(
            (word, text))
    kept = {}
    for found in forms.values():
        step = max(1, len(found) // PER_FORM)
        for word, text in found[::step][:PER_FORM] + [item for item in found if item[0] in EXTRA]:
            kept[word] = text
    return [kept[word] for word in sorted(kept)]
OUTPUT = Path(__file__).resolve().parents[1] / 'tests/fixtures/swift_instruction_fields.txt'


def systematic_words():
    """Per form: each register field through values that an immediate or a condition could pass for, and the
    immediate and condition fields through values that look like x19 to x30 when they are misread."""
    FORMS = []

    def F(base, regs, imms=()):
        FORMS.append((base, regs, imms))

    V=[0,1,15,16,18,19,28,29,30,31]
    IMM=[0,1,19,20,23,28,29,30]
    D3=(0,5,16); D2=(0,5)
    for sf in (0,1<<31):
        for op in (0x11000000,0x31000000,0x51000000,0x71000000): F(sf|op,D2,[(10,12)])
        for op in (0x0B000000,0x2B000000,0x4B000000,0x6B000000): F(sf|op,D3,[(10,6)]); F(sf|op|0x00200000|0xC000,D3,[(10,3)])
        for op in (0x0A000000,0x2A000000,0x4A000000,0x6A000000): F(sf|op,D3,[(10,6)]); F(sf|op|0x200000,D3)
        n=0x400000 if sf else 0
        for op in (0x12000000,0x32000000,0x52000000,0x72000000): F(sf|op|n,D2,[(10,5),(16,5)])
        for op in (0x12800000,0x52800000,0x72800000): F(sf|op,(0,),[(5,16)])
        for op in (0x13000000,0x33000000,0x53000000): F(sf|op|n,D2,[(10,5),(16,5)])
        F(sf|0x13800000|n,D3,[(10,5)])
        F(sf|0x1A000000,D3); F(sf|0x3A000000,D3); F(sf|0x5A000000,D3); F(sf|0x7A000000,D3)
        for op in (0x1A800000,0x1A800400,0x5A800000,0x5A800400): F(sf|op,D3,[(12,4)])
        for op in (0x3A400000,0x7A400000): F(sf|op,(5,16),[(12,4),(0,4)]); F(sf|op|0x800,(5,),[(12,4),(0,4),(16,5)])
        for o in range(0,2): F(sf|0x1B000000|o<<15,(0,5,10,16))
        for o in (0x0800,0x0C00,0x2000,0x2400,0x2800,0x2C00): F(sf|0x1AC00000|o,D3)
        for o in (0,0x400,0x800,0x1000,0x1400): F(sf|0x5AC00000|o,D2)
    for op in (0x9B200000,0x9BA00000,0x9B208000,0x9BA08000): F(op,(0,5,10,16))
    F(0x9B407C00,D3);F(0x9BC07C00,D3)
    for k in range(18): F(0xDAC10000|k<<10,D2)
    F(0xDAC143E0,(0,));F(0xDAC147E0,(0,))
    F(0x9AC03000,D3)  # PACGA
    for op in (0xD61F0000,0xD63F0000,0xD65F0000,0xD61F081F,0xD61F0C1F,0xD63F081F,0xD63F0C1F): F(op,(5,))
    for op in (0xD71F0800,0xD71F0C00,0xD73F0800,0xD73F0C00): F(op,(5,0))
    for w in (0xD65F0BFF,0xD65F0FFF,0xD503201F,0xD503233F,0xD503237F,0xD50323BF,0xD50323FF,0xD50320FF,0xD503245F,0xD4200020,0x00000001): F(w,())
    F(0x14000000,(),[(0,26)]);F(0x94000000,(),[(0,26)]);F(0x54000000,(),[(5,19),(0,4)])
    for op in (0x34000000,0x35000000,0xB4000000,0xB5000000): F(op,(0,),[(5,19)])
    for op in (0x36000000,0x37000000,0xB6000000,0xB7000000): F(op,(0,),[(5,14),(19,5)])
    for op in (0x10000000,0x90000000,0x30000000): F(op,(0,),[(5,19)])
    for op in (0x18000000,0x58000000,0x98000000,0xD8000000,0x1C000000,0x5C000000,0x9C000000): F(op,(0,),[(5,19)])
    # MRS / MSR
    for w in (0xD53B4200,0xD51B4200,0xD53BD040,0xD51BD040,0xD53B2400,0xD53B2420,0xD5384100,0xD50B7520,0xD50B7E20): F(w,(0,))
    # single loads and stores
    for size in range(4):
      for v in (0,1):
        for opc in range(4):
            base=size<<30|0x38000000|v<<26|opc<<22
            F(base|0x01000000,D2,[(10,12)])
            for mode in (0,1,3,2): F(base|mode<<10,D2,[(12,9)])
            for opt in (2,3,6,7):
                for s in (0,1): F(base|0x200800|opt<<13|s<<12,D3)
    # pairs
    for opc in range(4):
      for v in (0,1):
        for mode in range(4):
          for L in (0,1): F(opc<<30|0x28000000|v<<26|mode<<23|L<<22,(0,5,10),[(15,7)])
    # LDRAA/LDRAB
    for m in (0,1):
      for w in (0,1): F(0xF8200400|m<<23|w<<11,D2,[(12,9)])
    # atomics
    for size in range(4):
        for A in (0,1):
          for R_ in (0,1):
            for o in range(9): F(size<<30|0x38200000|A<<23|R_<<22|o<<12,D3)
        F(size<<30|0x38BFC000,D2)
        # exclusives, ordered, CAS
        for o2 in (0,1):
          for L in (0,1):
            for o1 in (0,1):
              for o0 in (0,1):
                base=size<<30|0x08000000|o2<<23|L<<22|o1<<21|o0<<15
                if o1 and size>=2 and not o2: F(base,(0,5,10,16))
                elif o1 and size<2 and not o2: F(base|0x7C00,(0,5,16))
                elif o1 and o2: F(base|0x7C00,(0,5,16))
                elif not o1: F(base|0x7C00|(0 if L and not o2 else 0),(0,5,16) if not L and not o2 else (0,5)) if not (o2==0 and L==0) else F(base|0x7C00,(0,5,16))
    # LDAPUR/STLUR
    for size in range(4):
        for opc in range(4): F(size<<30|0x19000000|opc<<22,D2,[(12,9)])
    # vector moves and FP
    for w in (0x1E260000,0x9E660000,0x1E270000,0x9E670000,0x9EAE0000,0x9EAF0000,0x1E220000,0x9E220000,0x1E230000,0x1E380000,0x9E780000,0x1E204000,0x1E604000,0x1E221000,
              0x0E040C00,0x4E080C00,0x4E041C00,0x4E081C00,0x0E043C00,0x4E083C00,0x0E042C00,0x1E02FC00,0x9E42FC00,0x1E180000|0xFC00,0x1E7E0000):
        F(w,D2)
    for w in (0x1E202000,0x1E602000,0x1E202008,0x1E202010): F(w,(5,16))
    for w in (0x1E200C00,0x1E600C00): F(w,(0,5,16),[(12,4)])
    for w in (0x1E200400,0x1E600410): F(w,(5,16),[(12,4),(0,4)])
    for w in (0x1E201000,0x1E601000): F(w,(0,),[(13,8)])
    for w in (0x1E202800,0x4E208400,0x6E208400,0x4EA01C00): F(w,D3)
    F(0x0F000400,(0,),[(16,3),(5,5)]);F(0x6F00E400,(0,),[(16,3),(5,5)])
    # structures
    for w in (0x4C407000,0x4C007000,0x4CDF7000,0x4CC07000,0x0D400000,0x4DDF8400,0x4DC0C800): F(w,(0,5,16) if w>>23&1 else D2)
    # flag words
    for w in (0x3A00080D,0x3A00480D): F(w,(5,))
    F(0xBA000400,(5,),[(15,6),(0,4)])

    c=set()
    for base,regs,imms in FORMS:
        # a background with distinct registers
        bg=base
        for i,s in enumerate(regs): bg=(bg&~(31<<s))|([3,5,7,9][i]<<s)
        c.add(bg); c.add(base)
        for s in regs:
            for v in V: c.add((bg&~(31<<s))|v<<s)
        for v in V:
            w=base
            for s in regs: w=(w&~(31<<s))|v<<s
            c.add(w)
        for s,width in imms:
            m=(1<<width)-1
            vals={x&m for x in IMM}|{m, 1<<(width-1)}
            for x in IMM:
                for up in (0,5,10,16):
                    if x<<up<=m: vals.add(x<<up)
            for x in vals: c.add((bg&~(m<<s))|x<<s)
    return sorted(w & 0xFFFFFFFF for w in c)


# Roles by mnemonic -------------------------------------------------------------------------

def split(ops):
    out=[];depth=0;cur=''
    for ch in ops:
        if ch in '[{':depth+=1
        if ch in ']}':depth-=1
        if ch==',' and depth==0: out.append(cur.strip());cur=''
        else:cur+=ch
    if cur.strip():out.append(cur.strip())
    return out
def g(t):
    m=re.fullmatch(r'([xw])(\d+)',t)
    if m:return int(m.group(2))
    if t in('sp','wsp'):return 31
    return None   # zero register and everything else
DEST=set('adc adcs add adds adr adrp and ands asr bic bics cls clz csel csinc csinv csneg eon eor extr lsl lsr madd mov movn movz msub orn orr rbit rev rev16 rev32 ror sbc sbcs sbfiz sbfx sdiv smaddl smsubl smulh sub subs sxtb sxth sxtw ubfiz ubfx udiv umaddl umsubl umulh uxtb uxth pacga'.split())
KEEP=set('bfi bfxil bfc bfm movk'.split())
PAC=set('autda autdb autdza autdzb autia autib autiza autizb pacda pacdb pacdza pacdzb pacia pacib paciza pacizb xpacd xpaci'.split())
FPV=set('fmov scvtf ucvtf dup ins umov smov fcvtas fcvtau fcvtms fcvtmu fcvtns fcvtnu fcvtps fcvtpu fcvtzs fcvtzu fjcvtzs'.split())
def base_mn(mn): return mn.split('.')[0]
def roles(mn,ops,addr=0):
    """dict or None (not judged)"""
    o=split(ops); b=base_mn(mn)
    if b=='rmif' and not o:return None  # printed without operands by some versions
    R=set();W=set();d={}
    def rd(t):
        r=g(t)
        if r is not None:R.add(r)
    def wr(t):
        r=g(t)
        if r is not None:W.add(r)
    mem=None
    for i,t in enumerate(o):
        if t.startswith('['):
            pre=t.endswith('!'); inner=split(t.rstrip('!')[1:-1])
            mem={'base':g(inner[0]),'index':None,'offset':0,'ext':None,'wb':None}
            if len(inner)>1:
                if inner[1].startswith('#'): mem['offset']=int(inner[1][1:],0)
                else:
                    mem['index']=g(inner[1]);mem['offset']=None;mem['ext']=inner[2] if len(inner)>2 else None
                    R.add(mem['index']) if mem['index'] is not None else None
            rd(inner[0])
            if pre: mem['wb']='pre';mem['step']=mem['offset'];wr(inner[0])
            if i+1<len(o):
                mem['wb']='post';n=o[i+1];wr(inner[0])
                if n.startswith('#'): mem['step']=int(n[1:],0);mem['offset']=0
                else: mem['step']=None;rd(n)
            o=o[:i];break
    d['mem']=mem
    if b=='hint':
        n=int(o[0].lstrip('#'),0) if o else 0
        if n in(7,8,10,12,14) or 24<=n<=31:return None
    elif mn=='<unknown>':return None
    elif b in DEST and not (b=='mov' and '.' in mn) and o and (not re.match(r'[vqdshbz]\d',o[0])):
        wr(o[0]); [rd(t) for t in o[1:]]
    elif b in ('add','sub','and','orr','eor','bic','orn','mov','not','adds','cmeq','cmge','cmgt','cmhi','cmlt','cmtst','bif','bit','bsl','ext','fabd','fabs','fadd','faddp','fdiv','fmadd','fmaxnm','fminnm','fmul','fneg','fnmul','frinta','frintm','frintp','frintz','fsqrt','fsub','shl','shrn','uabd','umaxv','uminv','umull','ushl','ushll','ushll2','uzp1','xtn','xtn2','zip1','addp','addv','movi','fcmeq','fcmge','fcmgt','fcsel','fccmp','fccmpe','fcmp','fcmpe'):
        pass  # vector only (a general operand would show below)
        if any(g(t) is not None for t in o): return None
    elif b in FPV:
        if o and g(o[0]) is not None or o and o[0] in('xzr','wzr'): wr(o[0]); [rd(t) for t in o[1:]]
        else:[rd(t) for t in o]
    elif b in KEEP: rd(o[0]);wr(o[0]);[rd(t) for t in o[1:]]
    elif b in PAC: rd(o[0]);wr(o[0]);[rd(t) for t in o[1:]]
    elif b in('ccmn','ccmp','setf8','setf16','rmif','cbz','cbnz','tbz','tbnz'): [rd(t) for t in o]
    elif mn=='b' or mn.startswith('b.') or b in('brk','udf','dmb','nop'): pass
    elif b=='bl': W.add(30)
    elif b=='br' or b in('braa','brab','braaz','brabz'):[rd(t) for t in o]
    elif b in('blr','blraa','blrab','blraaz','blrabz'):[rd(t) for t in o];W.add(30)
    elif b=='ret': rd(o[0]) if o else R.add(30)
    elif b in('retaa','retab'): R|={30,31}
    elif b=='mrs': wr(o[0])
    elif b in('msr','dc','ic'): [rd(t) for t in o]
    elif b in('prfm','prfum'): pass
    elif b=='rprfm': [rd(t) for t in o]
    elif mem is not None:
        if b.startswith('casp'): rd(o[0]);rd(o[1]);wr(o[0]);wr(o[1]);rd(o[2]);rd(o[3])
        elif b.startswith('cas'): rd(o[0]);wr(o[0]);rd(o[1])
        elif b.startswith('swp') or re.match(r'ld(add|clr|eor|set|smax|smin|umax|umin)',b): rd(o[0]);wr(o[1])
        elif re.match(r'st(l)?x',b): wr(o[0]);[rd(t) for t in o[1:]]
        elif b.startswith('st'): [rd(t) for t in o]
        elif b in('ldp','ldpsw','ldnp','ldtp','ldtnp','ldxp','ldaxp'): wr(o[0]);wr(o[1])
        elif b.startswith('ld'):
            if o and not o[0].startswith('{'): wr(o[0])
        else: return None
    elif o and o[0].startswith('{'): return None
    elif b.startswith('ldr') and len(o)==2: wr(o[0]); d['literal']=int(o[1].split()[0],0) if o[1].startswith(('0x','#')) else None
    else: return None
    d['r']=R;d['w']=W;d['ops']=o
    return d


FLAGSET=('adds','adcs','ands','bics','subs','sbcs','ccmn','ccmp','fcmp','fcmpe','fccmp','fccmpe','setf8','setf16','rmif','fjcvtzs')
def mask(s): return sum(1<<r for r in set(s))
def line(w,mn,ops,ad):
    """'word cat R W [k=v]' or None when not judged."""
    t=roles(mn,ops,ad)
    if t is None: return None
    b=base_mn(mn); o=t['ops']; mem=t['mem']; extra=[]
    cat='d'
    if mn=='b' or mn.startswith('b.') or b in ('bl','cbz','cbnz','tbz','tbnz'):
        cat='j'; extra.append('t=%d' % signed64(int(o[-1], 0) - ad))
    elif b in ('br','blr','ret','retaa','retab') or b.startswith('braa') or b in('brab','braaz','brabz','blraa','blrab','blraaz','blrabz'): cat='i'
    elif mem is not None or b.startswith('ldr'): cat='m'
    if mem is not None:
        extra.append('b=%d'%mem['base'])
        if mem['wb']: extra.append('wb=%s'%('x' if mem['step'] is None else mem['step']))
        elif mem['index'] is None and mem['offset'] is not None: extra.append('o=%d'%mem['offset'])
        regs=[int(x[1:]) for x in o if re.fullmatch(r'[xw]\d+',x)]
        data=None
        if re.match(r'st(l)?x',b): data=[int(x[1:]) for x in o[1:] if re.fullmatch(r'[xw]\d+',x)]
        elif re.match(r'(swp|ld(add|clr|eor|set|smax|smin|umax|umin))',b): data=[int(x[1:]) for x in o[:1] if x[1:].isdigit()]
        elif b.startswith('casp'): data=[int(x[1:]) for x in o[2:] if x[1:].isdigit()]
        elif b.startswith('cas'): data=[int(x[1:]) for x in o[1:] if x[1:].isdigit()]
        elif b.startswith('st') and not o[0].startswith('{'): data=regs
        if data is not None: extra.append('s=%x'%mask(data))
    if 'literal' in t and t['literal'] is not None: extra.append('l=%d' % signed64(t['literal'] - ad))
    if b in FLAGSET: extra.append('f')
    if mn in('msr','mrs'): extra.append('sys')
    first=ops.split(',')[0]
    if re.fullmatch(r'w\d+',first) and int(first[1:]) in t['w']: extra.append('ww')
    if b in('subs','adds','ands','bics') and first in('xzr','wzr') or b in('ccmp','ccmn'): extra.append('fo')
    if mn in('ldr','ldur') and first[:1]=='w' and mem and mem['index'] is None: extra.append('lw')
    if mn=='ldp' and first[:1]=='w': extra.append('lp')
    # Addresses that move: a 64-bit data-processing word computes another value from its sources, except a move,
    # an address or constant, ADD/SUB of an immediate, MOVK of the high 16 bits, signing and flag-only words.
    if (cat=='d' and re.match(r'x\d',first) and b not in ('adr','adrp','movz','movn','msr','mrs','ccmn','ccmp')
            and not b.startswith(('pac','aut','xpac')) and not (b in ('add','sub','adds','subs') and ', #' in ops)
            and not (b=='orr' and re.match(r'x\d+, xzr, x\d+$',ops))
            and not (b=='movk' and 'lsl #48' in ops)):
        extra.append('c')  # every source but SP
    if first in ('wzr', 'wsp') or b in ('setf8', 'setf16', 'rmif') or b in ('ccmn', 'ccmp') and first[:1] == 'w':
        extra.append(KNOWN)
    if b in ('orr', 'orn') and first in ('wzr', 'xzr'):
        extra.append('nil')  # it makes nothing and sets nothing, so its sources lead nowhere
    written = vector_written(b, ops)
    if written:
        extra.append('v=%x' % mask(written))
    return ' '.join(['%08x'%w,cat,'%x'%mask(t['r']),'%x'%mask(t['w'])]+extra)


def signed64(value):
    return (value + 2 ** 63) % 2 ** 64 - 2 ** 63


def vector_written(base, ops):
    """The vector registers a word writes: a vector destination that is printed first, or the loaded list."""
    if not ops or base in ('fcmp', 'fcmpe', 'fccmp', 'fccmpe', 'msr', 'prfm', 'prfum') or base.startswith('st'):
        return []
    parts = split(ops)
    if parts[0].startswith('{'):
        found = []
        for item in parts[0].strip('{} ').split(','):
            ends = [int(n) for n in re.findall(r'v(\d+)', item)]
            if len(ends) == 2:
                ends = [(ends[0] + k) % 32 for k in range((ends[1] - ends[0]) % 32 + 1)]
            found.extend(ends)
        return found
    taken = parts[:2] if base in ('ldp', 'ldnp', 'ldtp', 'ldtnp', 'ldxp', 'ldaxp') else parts[:1]
    return [int(m.group(1)) for m in (re.match(r'[vqdshb](\d+)\b', part) for part in taken) if m]


def run(arguments):
    return subprocess.run(arguments, check=True, capture_output=True, text=True).stdout


def disassemble(words, clang, objdump):
    with tempfile.TemporaryDirectory() as folder:
        source, built = Path(folder, 'words.s'), Path(folder, 'words.o')
        source.write_text(''.join('.inst 0x%08x\n' % word for word in words))
        run([clang, '-target', 'arm64-apple-macos', '-c', str(source), '-o', str(built)])
        text = run([objdump, '--disassemble', '--disassemble-zeroes', '--mattr=+all', '-M', 'no-aliases', str(built)])
    for found in re.finditer(r'^\s*([0-9a-f]+):\s+([0-9a-f]{8})\s+(\S+)[ \t]*([^\n]*)$', text, re.M):
        address, word, mnemonic, operands = found.groups()
        operands = re.sub(r'\s*<[^>]*>', '', re.sub(r'\s*(;|//).*$', '', operands)).strip()
        yield int(word, 16), mnemonic, operands, int(address, 16)


def tool(given, name):
    if given:
        return given
    found = shutil.which(name)
    return found or run(['xcrun', '--find', name]).strip()


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--clang')
    parser.add_argument('--objdump')
    parser.add_argument('--out', type=Path, default=OUTPUT)
    args = parser.parse_args()
    clang, objdump = tool(args.clang, 'clang'), tool(args.objdump, 'llvm-objdump')
    version = next(line.strip() for line in run([objdump, '--version']).splitlines() if 'version' in line)
    groups, unjudged = {}, 0
    judged = set(systematic_words()) | set(NAMED)
    made_all = list(disassemble(sorted(judged | set(EXTRA)), clang, objdump))
    OPERANDS.write_text('\n'.join(['# Generated by scripts/gen-swift-instruction-fields.py; do not edit.',
                                    '# Disassembler: ' + version] + operands_text(made_all)) + '\n')
    for word, mnemonic, operands, address in made_all:
        if word not in judged:
            continue
        made = line(word, mnemonic, operands, address)
        if made is None:
            unjudged += 1
        else:
            groups.setdefault(mnemonic, []).append(made)
    text = ['# Generated by scripts/gen-swift-instruction-fields.py; do not edit.',
            '# Disassembler: ' + version,
            '# Words not judged (unknown to it, or no role stated): %d' % unjudged]
    for mnemonic in sorted(groups):
        text.append('# ' + mnemonic)
        text.extend(groups[mnemonic])
    args.out.write_text('\n'.join(text) + '\n')
    print(args.out.name, sum(map(len, groups.values())), 'words,', unjudged, 'not judged')


if __name__ == '__main__':
    main()
