#!/usr/bin/env python3
"""audio.py - sound for neon shorts.

Synthesizes sound effects timed from the story (plate clanks, thuds, risers, impacts,
whooshes, pops), lays them over the user's music track (or a quiet dark drone when there
is no music), loudness-normalizes the mix to about -14 LUFS and muxes it onto the video.

Called by neon.py at the end of a render. Standalone, to check the sound only:
    python3 audio.py STORY.json OUT.wav
"""
import json
import math
import os
import subprocess
import sys

import numpy as np
from scipy import signal

SR = 48000
_rng = np.random.default_rng(11)


# ---------------------------------------------------------------- building blocks
def _t(dur):
    return np.arange(int(dur * SR), dtype=np.float32) / SR


def _noise(n):
    return _rng.standard_normal(n).astype(np.float32)


def _sos(kind, f, order=2):
    nyq = SR / 2
    if kind == 'band':
        return signal.butter(order, [max(20, f[0]) / nyq, min(f[1], nyq * 0.95) / nyq], 'bandpass', output='sos')
    return signal.butter(order, min(f, nyq * 0.95) / nyq, kind, output='sos')


def _filt(x, kind, f, order=2):
    return signal.sosfilt(_sos(kind, f, order), x).astype(np.float32)


def _sweep(f0, f1, dur, curve=2.0):
    t = _t(dur)
    k = (t / max(dur, 1e-6)) ** (1 / curve)
    f = f0 * (f1 / f0) ** k
    return np.sin(2 * np.pi * np.cumsum(f) / SR).astype(np.float32)


def _env(n, attack=0.002, tau=0.2):
    t = np.arange(n, dtype=np.float32) / SR
    a = np.clip(t / max(attack, 1e-4), 0, 1)
    return a * np.exp(-t / tau)


def _partials(freqs, taus, amps, dur):
    t = _t(dur)
    out = np.zeros_like(t)
    for f, tau, a in zip(freqs, taus, amps):
        out += a * np.sin(2 * np.pi * f * t + _rng.random() * 6.28) * np.exp(-t / tau)
    return out


def _moving_band(x, f_start, f_end, q=1.4, block=512):
    """Band-pass with a centre that glides from f_start to f_end (block-wise)."""
    out = np.zeros_like(x)
    n = len(x)
    zi = None
    for i in range(0, n, block):
        k = i / max(1, n - 1)
        fc = f_start * (f_end / f_start) ** k
        lo, hi = fc / q, min(fc * q, SR * 0.45)
        sos = signal.butter(2, [lo / (SR / 2), hi / (SR / 2)], 'bandpass', output='sos')
        if zi is None:
            zi = np.zeros((sos.shape[0], 2))
        out[i:i + block], zi = signal.sosfilt(sos, x[i:i + block], zi=zi)
    return out.astype(np.float32)


# ---------------------------------------------------------------- effects (mono, peak about 1)
def sfx_tick():
    t = _t(0.06)
    s = np.sin(2 * np.pi * 2300 * t) * np.exp(-t / 0.006)
    s += _filt(_noise(len(t)), 'highpass', 3000) * np.exp(-t / 0.003) * 0.6
    return s * 0.35


def sfx_title():
    n = _noise(int(0.32 * SR))
    w = _moving_band(n, 700, 3200, 1.6) * np.sin(np.linspace(0, np.pi, len(n))) ** 2
    out = w * 0.5
    out[:len(sfx_tick())] += sfx_tick() * 0.6
    return out * 0.55


def sfx_pop():
    s = _sweep(260, 900, 0.09, 1.0) * _env(int(0.09 * SR), 0.002, 0.035)
    return s * 0.5


def _metal(freqs, taus, amps, dur, low=0.0):
    s = _partials(freqs, taus, amps, dur)
    n = len(s)
    s += _filt(_noise(n), 'highpass', 1800) * _env(n, 0.0005, 0.008) * 0.8
    if low:
        t = _t(dur)
        s += low * np.sin(2 * np.pi * 115 * t) * np.exp(-t / 0.06)
    return s


def sfx_load():
    a = _metal([523, 1187, 1795, 2490, 3310], [0.5, 0.35, 0.25, 0.18, 0.12], [1, .6, .45, .3, .2], 0.9, low=0.7)
    b = _metal([541, 1213, 1840], [0.3, 0.2, 0.15], [.6, .35, .2], 0.6)
    out = np.zeros(int(1.0 * SR), np.float32)
    out[:len(a)] += a
    o = int(0.09 * SR)
    out[o:o + len(b)] += b * 0.6
    return out * 0.35


def sfx_clank():
    """Plate hits the floor and bounces."""
    dur = 1.2
    out = np.zeros(int(dur * SR), np.float32)
    t = _t(0.4)
    thud = _sweep(80, 42, 0.4, 1.5) * np.exp(-t / 0.16)
    out[:len(thud)] += thud * 1.0
    for k, (off, g) in enumerate([(0.0, 1.0), (0.17, 0.45), (0.29, 0.22), (0.36, 0.1)]):
        m = _metal([310 * (1 + 0.01 * k), 790, 1460, 2210], [0.55, 0.38, 0.26, 0.18], [1, .55, .35, .2], 0.8)
        i = int(off * SR)
        seg = min(len(m), len(out) - i)
        out[i:i + seg] += m[:seg] * g * 0.55
    return out * 0.6


def sfx_thud():
    t = _t(0.6)
    s = _sweep(95, 38, 0.6, 1.4) * np.exp(-t / 0.2)
    n = _filt(_noise(len(t)), 'lowpass', 420) * np.exp(-t / 0.07) * 1.6
    cloth = _filt(_noise(len(t)), 'band', (200, 1300)) * np.exp(-t / 0.1) * 0.6
    return (s + n + cloth) * 0.75


def sfx_strain():
    dur = 1.1
    t = _t(dur)
    rum = _filt(_noise(len(t)), 'lowpass', 170, 3) * 2.5
    tone = np.sin(2 * np.pi * 52 * t) * (0.6 + 0.4 * np.sin(2 * np.pi * 9 * t))
    env = np.clip(t / 0.25, 0, 1) * np.clip((dur - t) / 0.15, 0, 1)
    return (rum + tone * 0.5) * env * 0.35


def sfx_riser(dur=1.2):
    n = _noise(int(dur * SR))
    w = _moving_band(n, 400, 6000, 1.5)
    tone = _sweep(180, 1400, dur, 1.0) * 0.25
    k = np.linspace(0, 1, len(n), dtype=np.float32) ** 2
    return (w + tone) * k * 0.6


def sfx_impact():
    t = _t(1.6)
    sub = _sweep(62, 30, 1.6, 2.5) * np.exp(-t / 0.55)
    thump = np.sin(2 * np.pi * 140 * t) * np.exp(-t / 0.1) * 0.6
    crack = _filt(_noise(len(t)), 'highpass', 1200) * np.exp(-t / 0.03) * 0.7
    return (sub + thump + crack) * 0.9


def sfx_boom():
    t = _t(2.2)
    s = sfx_impact()
    out = np.zeros(len(t), np.float32)
    out[:len(s)] += s
    shimmer = _partials([1046, 1568, 2093, 3136], [0.9, 0.8, 0.6, 0.5], [.25, .2, .14, .08], 2.2)
    shimmer *= np.clip(t / 0.05, 0, 1)
    return out + shimmer * 0.8


def sfx_whoosh():
    n = _noise(int(0.5 * SR))
    w = _moving_band(n, 300, 2200, 1.7)
    return w * np.sin(np.linspace(0, np.pi, len(n))) ** 2 * 0.55


def sfx_hit():
    t = _t(0.5)
    s = _sweep(120, 48, 0.5, 1.8) * np.exp(-t / 0.13)
    s += _filt(_noise(len(t)), 'band', (800, 5000)) * np.exp(-t / 0.02) * 0.5
    return s * 0.7


def sfx_coin():
    out = np.zeros(int(0.35 * SR), np.float32)
    a = _partials([2350, 3720, 5140, 6830], [0.12, 0.09, 0.07, 0.05], [1, .7, .45, .3], 0.3)
    a += _filt(_noise(len(a)), 'highpass', 4000) * _env(len(a), 0.0003, 0.004) * 0.6
    out[:len(a)] += a
    b = _partials([2520, 3990, 5480], [0.07, 0.05, 0.04], [.6, .4, .25], 0.2)
    o = int(0.045 * SR)
    out[o:o + len(b)] += b * 0.5
    return out * 0.25


def sfx_kaching():
    t = _t(1.5)
    out = _partials([1568, 2349, 3136, 4699], [0.7, 0.55, 0.4, 0.3], [1, .6, .4, .2], 1.5) * 0.35
    out += np.sin(2 * np.pi * 95 * t) * np.exp(-t / 0.08) * 0.4
    for k in range(5):
        c = sfx_coin()
        o = int((0.03 + 0.05 * k) * SR)
        out[o:o + len(c)] += c * (0.9 - 0.12 * k)
    return out * 0.8


def sfx_drain():
    dur = 1.2
    t = _t(dur)
    out = _sweep(1100, 160, dur, 1.2) * (0.6 + 0.4 * np.sin(2 * np.pi * 7 * t)) * np.exp(-t / 0.6) * 0.35
    for k in range(7):
        c = sfx_coin()
        o = int((0.05 + 0.09 * k) * SR)
        seg = min(len(c), len(out) - o)
        out[o:o + seg] += c[:seg] * (0.8 - 0.09 * k)
    return out * 0.8


def sfx_bell():
    """Notification ding."""
    t = _t(1.6)
    s = _partials([1318.5, 2637.0, 3955.5, 1975.5], [0.9, 0.5, 0.3, 0.6], [1.0, 0.45, 0.2, 0.3], 1.6)
    return s * np.clip(t / 0.004, 0, 1) * 0.45


def sfx_punch():
    """Glove on a heavy bag."""
    t = _t(0.3)
    thud = _sweep(130, 65, 0.3, 1.5) * np.exp(-t / 0.07)
    slap = _filt(_noise(len(t)), 'band', (500, 3000)) * np.exp(-t / 0.018) * 0.7
    return (thud + slap) * 0.55


def sfx_shutter():
    """Camera shutter: two quick mechanical clicks."""
    out = np.zeros(int(0.16 * SR), np.float32)
    for dt, g in ((0.0, 1.0), (0.055, 0.7)):
        n = int(0.03 * SR)
        c = _filt(_noise(n), 'band', (1800, 7000)) * _env(n, 0.0003, 0.004) * g
        c += _filt(_noise(n), 'band', (400, 1500)) * _env(n, 0.0005, 0.008) * 0.5 * g
        i = int(dt * SR)
        out[i:i + n] += c
    return out * 0.8


def sfx_heartbeat():
    """Lub-dub."""
    out = np.zeros(int(0.5 * SR), np.float32)
    for dt, f0, f1, g in ((0.0, 78, 44, 1.0), (0.17, 70, 48, 0.72)):
        t = _t(0.22)
        b = _sweep(f0, f1, 0.22, 1.6) * np.exp(-t / 0.075) * g
        b += _filt(_noise(len(t)), 'lowpass', 160) * _env(len(t), 0.004, 0.03) * 0.5 * g
        # upper body of the thump, so it still reads on phone speakers
        b += _sweep(2.2 * f0, 2.2 * f1, 0.22, 1.6) * np.exp(-t / 0.045) * 0.45 * g
        b += _filt(_noise(len(t)), 'band', (110, 420)) * _env(len(t), 0.002, 0.022) * 0.7 * g
        i = int(dt * SR)
        out[i:i + len(b)] += b
    return out * 0.95


def sfx_breath():
    """A hard exhale through the teeth."""
    dur = 0.65
    t = _t(dur)
    env = np.clip(t / 0.05, 0, 1) * np.exp(-np.clip(t - 0.05, 0, None) / 0.22)
    hiss = _filt(_noise(len(t)), 'band', (500, 2600)) * 0.8
    body = _filt(_noise(len(t)), 'band', (220, 700)) * 0.6
    return (hiss + body) * env * 0.45


def sfx_creak():
    """A loaded steel bar creaking: rapid friction ticks through two resonances."""
    dur = 0.75
    n = int(dur * SR)
    x = np.zeros(n, np.float32)
    t, k = 0.0, 0
    while t < dur - 0.01:
        rate = 38 + 40 * math.sin(math.pi * t / dur)        # ticks per second
        x[int(t * SR)] += (0.6 + 0.4 * _rng.random()) * math.sin(math.pi * t / dur)
        t += 1.0 / rate
        k += 1
    y = _filt(x, 'band', (700, 1100), 2) * 3.0 + _filt(x, 'band', (2000, 2700), 2) * 1.6
    y += _filt(x, 'band', (180, 320), 2) * 1.2
    return y.astype(np.float32) * 4.4


def sfx_drip():
    """A drop landing in a puddle."""
    t = _t(0.12)
    s_ = _sweep(700, 1500, 0.12, 0.6) * np.exp(-t / 0.035) * 0.6
    s_ += _filt(_noise(len(t)), 'band', (1500, 5000)) * _env(len(t), 0.0003, 0.004) * 0.4
    return s_ * 0.6


def sfx_splash():
    """Feet landing in a puddle."""
    t = _t(0.6)
    wet = _filt(_noise(len(t)), 'band', (300, 4000)) * (np.exp(-t / 0.09) + 0.25 * np.exp(-t / 0.3))
    low = _sweep(110, 50, 0.6, 1.5) * np.exp(-t / 0.08) * 0.7
    return (wet * 0.9 + low) * 0.45


def sfx_powerup():
    """A battery charging up: a rising sweep and a bright double chime."""
    t = _t(0.9)
    sw = _sweep(220, 880, 0.9, 1.0) * np.clip(t / 0.05, 0, 1) * np.exp(-np.clip(t - 0.5, 0, None) / 0.15) * 0.35
    out = sw.copy()
    for dt, f in ((0.42, 1318.5), (0.55, 1760.0)):
        tt = _t(0.6)
        b = np.sin(2 * np.pi * f * tt) * np.exp(-tt / 0.18) * 0.35
        i = int(dt * SR)
        out[i:i + len(b)] += b[:len(out) - i]
    return out.astype(np.float32)


def sfx_lowbatt():
    """Low battery: two short descending beeps."""
    out = np.zeros(int(0.42 * SR), np.float32)
    for dt, f in ((0.0, 1046.5), (0.2, 784.0)):
        tt = _t(0.14)
        b = np.sin(2 * np.pi * f * tt) * np.clip(tt / 0.005, 0, 1) * np.clip((0.14 - tt) / 0.02, 0, 1) * 0.42
        i = int(dt * SR)
        out[i:i + len(b)] += b
    return out


def sfx_powerdown():
    """Power dying: a falling tone that sags into a low hum and stops."""
    t = _t(1.3)
    f = 520 * np.exp(-t / 0.35) + 38
    ph = 2 * np.pi * np.cumsum(f) / SR
    tone = (np.sin(ph) + 0.35 * np.sin(2 * ph)) * np.exp(-t / 0.6) * 0.5
    buzz = _filt(_noise(len(t)), 'band', (90, 400)) * np.exp(-t / 0.25) * 0.25
    return ((tone + buzz) * np.clip((1.3 - t) / 0.1, 0, 1)).astype(np.float32)


def sfx_clock():
    """A dry clock tick (steady reps)."""
    t = _t(0.12)
    k = _filt(_noise(len(t)), 'band', (1800, 4200)) * _env(len(t), 0.0004, 0.006) * 1.4
    k += np.sin(2 * np.pi * 2300 * t) * np.exp(-t / 0.012) * 0.35
    k += np.sin(2 * np.pi * 650 * t) * np.exp(-t / 0.02) * 0.25
    return k.astype(np.float32) * 0.6


SFX = dict(tick=sfx_tick, title=sfx_title, pop=sfx_pop, load=sfx_load, clank=sfx_clank, thud=sfx_thud,
           strain=sfx_strain, riser=sfx_riser, impact=sfx_impact, boom=sfx_boom, whoosh=sfx_whoosh,
           hit=sfx_hit, coin=sfx_coin, kaching=sfx_kaching, drain=sfx_drain, bell=sfx_bell,
           punch=sfx_punch, shutter=sfx_shutter, heartbeat=sfx_heartbeat, breath=sfx_breath, creak=sfx_creak,
           drip=sfx_drip, splash=sfx_splash, powerup=sfx_powerup, lowbatt=sfx_lowbatt, powerdown=sfx_powerdown,
           clock=sfx_clock)


def drone_bed(dur):
    """Quiet dark pad for videos without music."""
    t = _t(dur)
    s = np.zeros_like(t)
    for f, a, lfo in [(55.0, 1.0, 0.07), (55.35, 0.8, 0.05), (82.4, 0.45, 0.09), (110.3, 0.25, 0.11)]:
        s += a * np.sin(2 * np.pi * f * t) * (0.75 + 0.25 * np.sin(2 * np.pi * lfo * t + f))
    air = _filt(_noise(len(t)), 'band', (300, 1400)) * 0.08
    s = _filt(s, 'lowpass', 300) + air
    fade = np.clip(t / 1.5, 0, 1) * np.clip((dur - t) / 1.0, 0, 1)
    return (s * fade * 0.09).astype(np.float32)


def reverb(x_st, rt=1.3, wet=0.18):
    n = int(rt * SR)
    t = np.arange(n) / SR
    ir = np.stack([_filt(_noise(n), 'lowpass', 6000) * np.exp(-t * 6.9 / rt) for _ in range(2)], 1)
    ir /= np.sqrt((ir ** 2).sum(0, keepdims=True)) + 1e-9
    wet_sig = np.stack([signal.fftconvolve(x_st[:, c], ir[:, c])[:len(x_st)] for c in range(2)], 1)
    return x_st + wet * wet_sig.astype(np.float32)


# ---------------------------------------------------------------- mixing
def build_sfx(cues, duration):
    n = int(math.ceil(duration * SR)) + SR
    bus = np.zeros((n, 2), np.float32)
    cache = {}
    for (t, kind, pan, gain) in cues:
        if kind not in SFX or t < -1:
            continue
        if kind not in cache:
            cache[kind] = SFX[kind]()
        s = cache[kind] * gain
        i = int(max(0.0, t) * SR)
        if i >= n:
            continue
        seg = min(len(s), n - i)
        p = (max(-1.0, min(1.0, pan * 0.6)) + 1) * math.pi / 4
        bus[i:i + seg, 0] += s[:seg] * math.cos(p)
        bus[i:i + seg, 1] += s[:seg] * math.sin(p)
    bus = reverb(bus)
    return bus[:int(duration * SR)]


def load_music(path, start, duration):
    cmd = ['ffmpeg', '-loglevel', 'error', '-ss', str(start), '-t', str(duration + 0.1), '-i', path,
           '-f', 'f32le', '-ac', '2', '-ar', str(SR), '-']
    raw = subprocess.run(cmd, capture_output=True, check=True).stdout
    m = np.frombuffer(raw, np.float32).reshape(-1, 2).copy()
    n = int(duration * SR)
    if len(m) < n:
        m = np.concatenate([m, np.zeros((n - len(m), 2), np.float32)])
    return m[:n]


def _rms(x):
    active = np.abs(x).max(1) > 1e-3 if x.ndim == 2 else np.abs(x) > 1e-3
    if not active.any():
        return 1e-6
    return float(np.sqrt((x[active] ** 2).mean()))


def make_mix(story):
    a = story.audio
    dur = story.duration
    n = int(dur * SR)
    sfx = build_sfx(story.cues, dur) if a.get('sfx', True) else np.zeros((n, 2), np.float32)
    music = None
    if a.get('music'):
        mp = a['music'] if os.path.isabs(a['music']) else os.path.join(story.dir, a['music'])
        music = load_music(mp, float(a.get('music_start', 0.0)), dur)
        fo = float(a.get('music_fade_out', 1.2))
        k = np.clip((dur - np.arange(n) / SR) / max(fo, 1e-3), 0, 1).astype(np.float32)
        music *= k[:, None]
        music *= 10 ** (float(a.get('music_db', 0.0)) / 20)
        mr = _rms(music)
        sr = _rms(sfx)
        sfx *= (mr * 10 ** (float(a.get('sfx_db', -7.0)) / 20)) / max(sr, 1e-6)
        mix = music + sfx
    else:
        bed = drone_bed(dur) if a.get('bed', 'drone') == 'drone' else np.zeros(n, np.float32)
        mix = sfx + bed[:, None] * (10 ** (float(a.get('bed_db', 0.0)) / 20))
    fade = np.clip((dur - np.arange(n) / SR) / 0.6, 0, 1).astype(np.float32)
    return (mix * fade[:, None]).astype(np.float32)


def write_wav(path, x):
    import wave
    x = np.clip(x, -1, 1)
    pcm = (x * 32767).astype('<i2')
    with wave.open(path, 'wb') as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(pcm.tobytes())


def loudnorm(src, dst, target=-14.0):
    """Two-pass EBU R128 normalisation (linear) with ffmpeg."""
    p1 = subprocess.run(['ffmpeg', '-hide_banner', '-i', src, '-af',
                         'loudnorm=I=%s:TP=-1.5:LRA=11:print_format=json' % target, '-f', 'null', '-'],
                        capture_output=True, text=True)
    txt = p1.stderr[p1.stderr.rfind('{'):p1.stderr.rfind('}') + 1]
    try:
        m = json.loads(txt)
        af = ('loudnorm=I=%s:TP=-1.5:LRA=11:measured_I=%s:measured_TP=%s:measured_LRA=%s:'
              'measured_thresh=%s:offset=%s:linear=true' % (target, m['input_i'], m['input_tp'], m['input_lra'],
                                                           m['input_thresh'], m['target_offset']))
    except Exception:
        af = 'loudnorm=I=%s:TP=-1.5:LRA=11' % target
    # back to the mix rate before limiting (alimiter misses transients at loudnorm's internal 192 kHz),
    # then keep headroom for AAC overshoot on sharp transients
    af += ',aresample=%d,alimiter=limit=0.71:level=false' % SR
    subprocess.run(['ffmpeg', '-y', '-loglevel', 'error', '-i', src, '-af', af, '-ar', str(SR), dst], check=True)


def finish(story, video_in, out_path):
    mix = make_mix(story)
    base = os.path.splitext(out_path)[0]
    raw, norm = base + '.mix_raw.wav', base + '.mix.wav'
    write_wav(raw, mix)
    loudnorm(raw, norm, float(story.audio.get('lufs', -14.0)))
    subprocess.run(['ffmpeg', '-y', '-loglevel', 'error', '-i', video_in, '-i', norm, '-map', '0:v', '-map', '1:a',
                    '-c:v', 'copy', '-c:a', 'aac', '-b:a', '192k', '-shortest', '-movflags', '+faststart', out_path],
                   check=True)
    os.remove(raw)
    if not story.audio.get('keep_wav'):
        os.remove(norm)
    print('audio: %s, %d sound cues%s' % ('music + sfx' if story.audio.get('music') else 'sfx + drone bed',
                                          len(story.cues), '' if story.audio.get('sfx', True) else ' (sfx off)'))


if __name__ == '__main__':
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from neon import Story
    st = Story(sys.argv[1])
    write_wav(sys.argv[2], make_mix(st))
    print('wrote', sys.argv[2])
