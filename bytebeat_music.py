"""Deterministic, sample-indexed electronic music at 48 kHz."""

from dataclasses import dataclass
import math

MUSIC_RATE = 48000
# bpm, root Hz, notes (semitones), kick mask, snare mask, wobble, color
STYLES = {
    'Dubstep': (140, 43.65, (0, 0, 3, -2, 0, 7, 5, 3), 0x1115, 0x1010, 2, 2),
    'Phonk': (155, 49, (0, 7, 12, 3, 10, 7, 3, -2), 0x2925, 0x1010, 1, 4),
    'Hard Techno': (154, 46.25, (0, 0, 0, 3, 0, 6, 0, -2), 0x1111, 0x1010, 4, 3),
    'Cyberpunk': (128, 41.2, (0, 3, 7, 10, -2, 3, 5, 8), 0x1515, 0x1010, 2, 3),
    'Drum & Bass': (174, 43.65, (0, 0, 5, 3, 0, -2, 7, 3), 0x0421, 0x1010, 3, 2),
    'Retro 8-bit': (132, 55, (0, 4, 7, 12, 9, 7, 4, 2), 0x1111, 0x1010, 1, 1),
    'Bass Boosted': (145, 36.71, (0, 0, -2, 0, 0, 3, 0, 5), 0x1517, 0x1010, 3, 2),
    'Experimental': (119, 46.25, (0, 6, 1, -5, 11, 3, -2, 8), 0x4949, 0x2080, 5, 5),
}


@dataclass(frozen=True)
class Music:
    style: str = 'Dubstep'
    bpm: float | None = None
    seconds: float = 32
    bass: float = 0.9
    drums: float = 0.8
    melody: float = 0.55
    drops: int = 2
    loop: bool = True
    mode: str = 'bytebeat'


def generate(opt):
    if opt.style not in STYLES or opt.mode not in ('bytebeat', 'floatbeat'):
        raise ValueError('Неизвестный стиль или режим генератора.')
    bpm, root, notes, kick, snare, wobble, color = STYLES[opt.style]
    bpm = bpm if opt.bpm is None else opt.bpm
    if not (50 <= bpm <= 240 and 4 <= opt.seconds <= 600 and 1 <= opt.drops <= 8
            and all(0 <= x <= 1 for x in (opt.bass, opt.drums, opt.melody))):
        raise ValueError('BPM: 50–240, длительность: 4–600 с, уровни: 0–1, дропы: 1–8.')
    if opt.seconds / opt.drops < 2:
        raise ValueError('На каждый дроп нужно не менее двух секунд.')
    size = round(opt.seconds * MUSIC_RATE)
    stop = f'i%={size};' if opt.loop else f'if(i>={size})return {128 if opt.mode == "bytebeat" else 0};'
    end = '128+Math.round(127*x)' if opt.mode == 'bytebeat' else 'x'
    frequencies = [round(root * 2 ** (n / 12), 6) for n in notes]
    formula = f'''(function(i){{{stop}
const s=i/48000,q=s*{bpm}/60,j=Math.floor(q*4),k=j%16,u=(q*4-j)*15/{bpm},
      p=s%({size}/48000/{opt.drops})/({size}/48000/{opt.drops}),
      d=p>=.34,a=d?1:p/.30,F={frequencies}[Math.floor(j/2)%8],
      P=2*Math.PI,S=Math.sin,E=Math.exp,N=((Math.imul(i^i>>>7,1597334677)>>>16)/32768-1),
      W=.25+.75*(.5+.5*S(P*q*{wobble}*(1+Math.floor(q/4)%2))),
      K=({kick}>>k&1)*S(P*(51*u+4*(1-E(-38*u))))*E(-22*u),
      R=({snare}>>k&1)*(.65*N+.35*S(P*173*u))*E(-25*u),
      H=(j%2?.8:.28)*N*E(-82*u),
      L=S(P*F*s)*.51+W*Math.tanh(2*S(P*F*2*s+1.8*S(P*F*s)))*.29,
      M=(S(P*F*4*s)+.35*S(P*F*{5+color}*s)+.2*S(P*F*8*s))*E(-9*u),
      cut=p>=.30&&p<.34?0:Math.min(1,p*120,(1-p)*120,Math.abs(p-.34)*135),
      x=Math.tanh(cut*(a*{opt.drums}*(K*(d?1:.38)+R*.46+H*.2)+{opt.bass}*L*(d?1:.10*a)+{opt.melody}*M*(d?.17:.23*a)));
return {end};}})(Math.max(0,Math.floor(t)))'''
    return formula, size
