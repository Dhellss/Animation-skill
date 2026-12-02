#!/usr/bin/env python3
"""beats.py - find the beat grid of a music track so the story can land on it.

    python3 beats.py MUSIC.mp3 [beats.json] [--start SECONDS] [--length SECONDS]

Prints the tempo, the first beat, bar (downbeat) times, strong hits and silences, and
writes beats.json (beats, downbeats, hits, silences, bpm). Point the story at it with
"audio": {"music": "MUSIC.mp3", "beats": "beats.json", "music_start": 0}; then event
times can be "b17" (beat 17), "bar5" (first beat of bar 5), "bar5+2" or "hit3".
Times in beats.json are measured from the start of the file.
"""
import argparse
import json
import subprocess

import numpy as np

SR = 22050
HOP = 512


def decode(path):
    raw = subprocess.run(['ffmpeg', '-loglevel', 'error', '-i', path, '-f', 'f32le', '-ac', '1', '-ar', str(SR), '-'],
                         capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.float32).copy()


def onset_envelope(y):
    n_fft = 2048
    win = np.hanning(n_fft).astype(np.float32)
    frames = 1 + (len(y) - n_fft) // HOP
    if frames < 8:
        raise SystemExit('track too short')
    idx = np.arange(n_fft)[None, :] + HOP * np.arange(frames)[:, None]
    spec = np.abs(np.fft.rfft(y[idx] * win, axis=1))
    logs = np.log1p(100 * spec)
    full = np.maximum(0, np.diff(logs, axis=0)).sum(1)
    low = np.maximum(0, np.diff(logs[:, 1:17], axis=0)).sum(1)         # ~10-180 Hz: kicks / 808s
    full = np.concatenate([[0], full])
    low = np.concatenate([[0], low])
    k = np.hanning(5)
    k /= k.sum()

    def clean(x):
        x = np.convolve(x, k, 'same')
        x = np.maximum(x - np.convolve(x, np.ones(31) / 31, 'same'), 0)  # remove the slow trend
        return x / (x.std() + 1e-9)

    # the beat lives in the low end (kick, 808); hi-hats would pull the grid off-beat
    env = 0.7 * clean(low) + 0.3 * clean(full)
    return env, low, (np.abs(spec) ** 2).mean(1)


OFFSET = 1024 / SR   # frame index -> time of the window centre


def tempo(env, lo=70, hi=190):
    fps = SR / HOP
    ac = np.correlate(env, env, 'full')[len(env) - 1:]
    lags = np.arange(len(ac))
    bpm = 60 * fps / np.maximum(lags, 1)
    ok = (bpm >= lo) & (bpm <= hi)
    prior = np.exp(-0.5 * (np.log2(bpm / 125.0) / 0.9) ** 2)
    score = np.where(ok, ac * prior, 0)
    lag = int(np.argmax(score))
    if 1 < lag < len(ac) - 1:   # parabolic refinement
        a, b, c = score[lag - 1], score[lag], score[lag + 1]
        d = 0.5 * (a - c) / (a - 2 * b + c + 1e-9)
        return 60 * fps / (lag + d)
    return 60 * fps / lag


def track_beats(env, bpm, tight=100.0):
    fps = SR / HOP
    period = 60 * fps / bpm
    n = len(env)
    score = env.copy()
    back = -np.ones(n, int)
    lo, hi = int(round(period / 2)), int(round(period * 2))
    for i in range(n):
        a, b = i - hi, i - lo
        if b <= 0:
            continue
        a = max(a, 0)
        cand = np.arange(a, b)
        pen = -tight * np.log((i - cand) / period) ** 2
        j = int(np.argmax(score[cand] + pen))
        score[i] = env[i] + score[cand[j]] + pen[j]
        back[i] = cand[j]
    tail = np.arange(max(0, n - int(period)), n)
    i = int(tail[np.argmax(score[tail])])
    beats = []
    while i >= 0:
        beats.append(i)
        i = back[i]
    return np.array(beats[::-1]) / fps + OFFSET


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('music')
    ap.add_argument('out', nargs='?', default='beats.json')
    ap.add_argument('--bpm', type=float, help='force a tempo instead of estimating it')
    a = ap.parse_args()
    y = decode(a.music)
    dur = len(y) / SR
    env, low, power = onset_envelope(y)
    bpm = a.bpm or tempo(env)
    beats = track_beats(env, bpm)
    fps = SR / HOP
    # downbeats: the beat phase (mod 4) with the most low-end attack
    bi = np.clip(((beats - OFFSET) * fps).round().astype(int), 0, len(low) - 1)
    lw = np.array([low[max(0, i - 3):i + 4].max() for i in bi]) if len(bi) else np.zeros(0)
    phase = int(np.argmax([lw[p::4].sum() for p in range(4)])) if len(bi) >= 8 else 0
    downbeats = beats[phase::4]
    # strong hits
    thr = env.mean() + 2.5 * env.std()
    hits = []
    for i in range(1, len(env) - 1):
        if env[i] > thr and env[i] >= env[i - 1] and env[i] >= env[i + 1]:
            t = i / fps + OFFSET
            if not hits or t - hits[-1] > 0.25:
                hits.append(t)
    # silences
    db = 10 * np.log10(power + 1e-12)
    quiet = db < db.max() - 45
    sil, s0 = [], None
    for i, q in enumerate(quiet):
        if q and s0 is None:
            s0 = i
        if (not q or i == len(quiet) - 1) and s0 is not None:
            if (i - s0) / fps >= 0.2:
                sil.append([round(s0 / fps + OFFSET, 3), round(i / fps + OFFSET, 3)])
            s0 = None
    out = dict(bpm=round(float(bpm), 2), duration=round(dur, 3), beats=[round(float(x), 3) for x in beats],
               downbeats=[round(float(x), 3) for x in downbeats], hits=[round(x, 3) for x in hits], silences=sil)
    with open(a.out, 'w') as f:
        json.dump(out, f, indent=1)
    bl = 60 / bpm
    print('tempo %.1f BPM (beat %.3f s, bar %.3f s), %d beats, first beat %.3f s, track %.2f s'
          % (bpm, bl, 4 * bl, len(beats), beats[0] if len(beats) else 0, dur))
    print('bars:', ', '.join('%d=%.2f' % (i + 1, t) for i, t in enumerate(downbeats[:24])))
    print('strong hits:', ', '.join('%.2f' % t for t in hits[:30]))
    print('silences:', ', '.join('%.2f-%.2f' % tuple(s) for s in sil) or 'none')
    print('wrote', a.out)


if __name__ == '__main__':
    main()
