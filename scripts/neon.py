#!/usr/bin/env python3
"""neon.py - render a neon stick-figure short (1080x1920, 30 fps) from a story JSON.

    python3 neon.py STORY.json OUT.mp4                 full render, with sound
    python3 neon.py STORY.json SHEET.jpg --stills 1,6.5,12   contact sheet of stills
    python3 neon.py STORY.json FRAME.png --frame 6.5          one full-size frame

Options: --draft (half resolution), --no-audio, --workers N, --crf N
The story format is documented in ../references/story-format.md.
"""
import argparse
import json
import math
import os
import re
import subprocess
import sys
import tempfile
from collections import OrderedDict

import numpy as np
import cv2
from PIL import Image, ImageDraw, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL_DIR = os.path.dirname(HERE)
sys.path.insert(0, HERE)

W, H = 1080, 1920
FLOOR_Y = 1300.0                 # screen y of the floor (camera pivots around it)
HEAD_R = 28.0                    # world units = px at zoom 1
STROKE = 15.0
LEN = dict(torso=108.0, neck=6.0, uarm=62.0, farm=60.0, thigh=98.0, shin=80.0, foot=22.0)
ARM = LEN['uarm'] + LEN['farm']
SHOULDER_DROP = 12.0             # shoulders sit a little below the neck
ANKLE_Y = 8.0
VALUE_Y, NAME_Y, TAG_Y = 452.0, 400.0, -60.0
TITLE_Y, SUB_Y = 250.0, 318.0
SPACING = 265.0
BG = np.array([0.030, 0.032, 0.038], np.float32)

PALETTE = {  # default colors for common trait names
    'EGO': '#FF5A5F', 'MOTIVATION': '#5EC8FF', 'DISCIPLINE': '#F4F4F4', 'OBSESSION': '#FFD23F',
    'TALENT': '#3EE6C1', 'CONSISTENCY': '#9B7BFF', 'LAZINESS': '#9A9A9A', 'FEAR': '#B57BFF',
    'HYPE': '#FF9F43', 'EXCUSES': '#8E8E8E', 'PATIENCE': '#7CFF6B', 'GREED': '#3DDC84',
}
EXTRA_COLORS = ['#FF5A5F', '#5EC8FF', '#F4F4F4', '#FFD23F', '#3EE6C1', '#9B7BFF', '#FF9F43', '#7CFF6B']


# ---------------------------------------------------------------- math helpers
def clamp01(x):
    return 0.0 if x < 0 else 1.0 if x > 1 else x


def smooth(x):
    x = clamp01(x)
    return x * x * (3 - 2 * x)


def ease_out(x):
    x = clamp01(x)
    return 1 - (1 - x) ** 3


def ease_in(x):
    x = clamp01(x)
    return x ** 3


def ease_in_out(x):
    x = clamp01(x)
    return 4 * x ** 3 if x < 0.5 else 1 - (-2 * x + 2) ** 3 / 2


def out_back(x, s=1.7):
    x = clamp01(x) - 1
    return 1 + (s + 1) * x ** 3 + s * x ** 2


EASES = {'inout': ease_in_out, 'out': ease_out, 'in': ease_in, 'linear': clamp01, 'smooth': smooth}


def lerp(a, b, t):
    return a + (b - a) * t


def lerp_ang(a, b, t):
    d = (b - a + 180.0) % 360.0 - 180.0
    return a + d * t


def wobble(t, seed=0.0):
    """Deterministic jitter in [-1, 1] (sum of fast sines)."""
    return (math.sin(t * 71.0 + seed) * 0.5 + math.sin(t * 113.0 + seed * 2.3) * 0.3
            + math.sin(t * 173.0 + seed * 4.1) * 0.2)


def hex_rgb(h):
    h = h.lstrip('#')
    if len(h) == 3:
        h = ''.join(c * 2 for c in h)
    return np.array([int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4)], np.float32)


def V(angle, length, face=1):
    r = math.radians(angle)
    return np.array([math.cos(r) * length * face, math.sin(r) * length])


# ---------------------------------------------------------------- fonts & text
FONT_NAMES = {'light': 'Inter-Light', 'regular': 'Inter-Regular', 'medium': 'Inter-Medium',
              'semibold': 'Inter-SemiBold', 'bold': 'Inter-Bold', 'bolditalic': 'Inter-BoldItalic',
              'black': 'Inter-Black'}
FC_STYLE = {'light': 'Light', 'regular': 'Regular', 'medium': 'Medium', 'semibold': 'SemiBold',
            'bold': 'Bold', 'bolditalic': 'Bold Italic', 'black': 'Black'}
DEJAVU = {'bolditalic': 'DejaVuSans-BoldOblique', 'bold': 'DejaVuSans-Bold', 'black': 'DejaVuSans-Bold',
          'semibold': 'DejaVuSans-Bold'}
_font_path_cache = {}


def font_path(key):
    if key in _font_path_cache:
        return _font_path_cache[key]
    name = FONT_NAMES[key]
    dirs = [os.path.join(SKILL_DIR, 'assets', 'fonts'), '/usr/share/fonts/opentype/inter',
            '/usr/share/fonts/truetype/inter', os.path.expanduser('~/Library/Fonts'), '/Library/Fonts',
            os.path.expanduser('~/.fonts'), 'C:/Windows/Fonts']
    found = None
    for d in dirs:
        for ext in ('.otf', '.ttf'):
            p = os.path.join(d, name + ext)
            if os.path.exists(p):
                found = p
                break
        if found:
            break
    if not found:
        try:
            out = subprocess.run(['fc-match', '-f', '%{file}', 'Inter:style=' + FC_STYLE[key]],
                                 capture_output=True, text=True, timeout=5).stdout.strip()
            if out and 'inter' in os.path.basename(out).lower():
                found = out
        except Exception:
            pass
    if not found:
        dv = DEJAVU.get(key, 'DejaVuSans')
        for p in ['/usr/share/fonts/truetype/dejavu/' + dv + '.ttf', dv + '.ttf']:
            if os.path.exists(p):
                found = p
                break
    _font_path_cache[key] = found
    return found


_font_cache = {}


def get_font(key, size):
    k = (key, size)
    if k not in _font_cache:
        p = font_path(key)
        _font_cache[k] = ImageFont.truetype(p, size) if p else ImageFont.load_default()
    return _font_cache[k]


class TextSprites:
    """Renders text (with letter spacing) to float alpha masks, cached."""

    def __init__(self, cap=3000):
        self.cache = OrderedDict()
        self.cap = cap

    def width(self, text, key, size, spacing=0.0):
        size = max(6, int(round(size)))
        font = get_font(key, size)
        if spacing:
            return sum(font.getlength(c) for c in text) + spacing * size * max(0, len(text) - 1)
        return font.getlength(text)

    def get(self, text, key, size, spacing=0.0):
        size = max(6, int(round(size)))
        ck = (text, key, size, round(spacing, 3))
        hit = self.cache.get(ck)
        if hit is not None:
            self.cache.move_to_end(ck)
            return hit
        font = get_font(key, size)
        ascent, descent = font.getmetrics()
        bb = font.getbbox('H')
        cap_h = bb[3] - bb[1]
        if spacing:
            adv = [font.getlength(c) for c in text]
            total = sum(adv) + spacing * size * max(0, len(text) - 1)
        else:
            total = font.getlength(text)
        pad = int(size * 0.45) + 2
        img = Image.new('L', (int(math.ceil(total)) + 2 * pad, ascent + descent + 2 * pad), 0)
        d = ImageDraw.Draw(img)
        if spacing:
            x = float(pad)
            for c, a in zip(text, adv):
                d.text((x, pad + ascent), c, font=font, fill=255, anchor='ls')
                x += a + spacing * size
        else:
            d.text((pad, pad + ascent), text, font=font, fill=255, anchor='ls')
        arr = np.asarray(img, np.float32) / 255.0
        cx = pad + total / 2.0
        cy = pad + ascent - cap_h / 2.0
        res = (arr, cx, cy)
        self.cache[ck] = res
        if len(self.cache) > self.cap:
            self.cache.popitem(last=False)
        return res


# ---------------------------------------------------------------- pose library
STAND = dict(torso=90, head=0, ua_n=-95, fa_n=-89, ua_f=-85, fa_f=-91, th_n=-90, sh_n=-90, th_f=-90,
             sh_f=-90, ft_n=0, ft_f=0)
LIFT_TOP = dict(STAND, ua_n=-90, fa_n=-90, ua_f=-90, fa_f=-90)
LIFT_BOTTOM = dict(torso=35, head=25, ua_n=-90, fa_n=-90, ua_f=-90, fa_f=-90, th_n=-25, sh_n=-95,
                   th_f=-25, sh_f=-95, ft_n=0, ft_f=0)
SLUMP = dict(STAND, torso=96, head=-28, ua_n=-97, fa_n=-93, ua_f=-93, fa_f=-95)
SIT = dict(torso=104, head=-12, ua_n=-35, fa_n=-15, ua_f=-45, fa_f=-25, th_n=33, sh_n=-50, th_f=28,
           sh_f=-55, ft_n=0, ft_f=0)
SIT_SAD = dict(SIT, torso=112, head=-38, ua_n=-55, fa_n=-80, ua_f=-60, fa_f=-85)
LIE = dict(torso=178, head=4, ua_n=-170, fa_n=-178, ua_f=-160, fa_f=-175, th_n=2, sh_n=0, th_f=-2,
           sh_f=-3, ft_n=80, ft_f=80)
CELEBRATE = dict(STAND, head=10, ua_n=35, fa_n=66, ua_f=145, fa_f=114)
FLEX = dict(STAND, head=6, ua_n=8, fa_n=95, ua_f=172, fa_f=85)
POSES = dict(stand=STAND, lift_top=LIFT_TOP, lift_bottom=LIFT_BOTTOM, slump=SLUMP, sit=SIT, sit_sad=SIT_SAD,
             lie=LIE, celebrate=CELEBRATE, flex=FLEX)
ANGLE_KEYS = list(STAND.keys())


class Pose:
    __slots__ = ('a', 'hip', 'face', 'plate', 'shake', 'props', 'j', 'fx')

    def __init__(self, a, hip, face=1, plate=None, shake=0.0, props=None, j=None, fx=None):
        self.a = a            # dict of angles (deg, facing right)
        self.hip = hip        # np.array world position of the hip
        self.face = face
        self.plate = plate    # None or dict(mode='hand'|'free', pos=np.array, kg=float)
        self.shake = shake
        self.props = props or []   # book / phone drawn with the figure
        self.j = j            # front-view figures: explicit world joints (pull-up scenes)
        self.fx = fx or {}    # extra drawing info (eyes, strain)


def hip_from_feet(a, ankle_x, face=1):
    ankle = np.array([ankle_x, ANKLE_Y])
    knee = ankle - V(a['sh_n'], LEN['shin'], face)
    return knee - V(a['th_n'], LEN['thigh'], face)


def joints(p):
    a, f, hip = p.a, p.face, p.hip
    neck = hip + V(a['torso'], LEN['torso'], f)
    head = neck + V(a['torso'] + a['head'], LEN['neck'] + HEAD_R, f)
    sh = hip + V(a['torso'], LEN['torso'] - SHOULDER_DROP, f)
    j = dict(hip=hip, neck=neck, head=head, sh=sh)
    for s in ('n', 'f'):
        k = hip + V(a['th_' + s], LEN['thigh'], f)
        an = k + V(a['sh_' + s], LEN['shin'], f)
        j['k' + s], j['a' + s], j['t' + s] = k, an, an + V(a['ft_' + s], LEN['foot'], f)
        e = sh + V(a['ua_' + s], LEN['uarm'], f)
        j['e' + s], j['h' + s] = e, e + V(a['fa_' + s], LEN['farm'], f)
    return j


def blend_pose(p0, p1, k):
    if p0.j is not None or p1.j is not None:          # front view: blend the joints themselves
        if p0.j is None or p1.j is None:
            return p1
        j = {key: p0.j[key] + (p1.j[key] - p0.j[key]) * k for key in p1.j}
        fx = {key: lerp(p0.fx.get(key, v), v, k) for key, v in p1.fx.items()}
        return Pose(p1.a, j['hip'], p1.face, None, lerp(p0.shake, p1.shake, k), p1.props, j, fx)
    a = {key: lerp_ang(p0.a[key], p1.a[key], k) for key in ANGLE_KEYS}
    hip = p0.hip + (p1.hip - p0.hip) * k
    plate = p1.plate
    if p0.plate and p1.plate and k < 1:
        pos0 = plate_pos(p0)
        pos1 = plate_pos(p1)
        plate = dict(p1.plate, mode='free', pos=pos0 + (pos1 - pos0) * k)
    elif p0.plate and not p1.plate and k < 1:
        plate = p0.plate if k < 0.5 else None
    return Pose(a, hip, p1.face, plate, lerp(p0.shake, p1.shake, k), p1.props if k >= 0.5 else p0.props)


def plate_radius(kg):
    return 34.0 + 22.0 * clamp01((kg - 60.0) / 240.0)


def plate_pos(p):
    if p.plate is None:
        return None
    if p.plate['mode'] == 'hand':
        return joints(p)['hn']
    return p.plate['pos']


def plate_drop_path(dt, p0, r, face, roll=45.0):
    """Plate released at p0 (world); returns its position dt seconds later."""
    if dt <= 0:
        return p0.copy()
    g = 2600.0
    h0 = max(0.0, p0[1] - r)
    t_land = math.sqrt(2 * h0 / g) if h0 > 0 else 0.0
    if dt < t_land:
        y = p0[1] - 0.5 * g * dt * dt
        x = p0[0] + face * roll * 0.2 * dt / max(t_land, 1e-3)
        return np.array([x, y])
    u = dt - t_land
    bh = 0.10 * h0
    tb = 2 * math.sqrt(2 * bh / g) if bh > 1 else 0.0
    y = r
    if u < tb:
        y = r + bh - 0.5 * g * (u - tb / 2) ** 2
    x = p0[0] + face * roll * (0.2 + 0.8 * (1 - math.exp(-u / 0.35)))
    return np.array([x, max(y, r)])


# ---------------------------------------------------------------- activities
def breathe(a, t, amt=1.0, seed=0.0):
    a = dict(a)
    a['torso'] += math.sin(t * 2.1 + seed) * 0.8 * amt
    a['head'] += math.sin(t * 2.1 + seed + 0.6) * 1.2 * amt
    return a


def lift_angles(p, kg):
    """p: 0 = bottom (bar near the floor), 1 = lockout."""
    kn = smooth(p)                      # knees extend first
    hp = smooth((p - 0.12) / 0.88)      # hips follow
    a = {k: lerp(LIFT_BOTTOM[k], LIFT_TOP[k], kn) for k in ('th_n', 'sh_n', 'th_f', 'sh_f')}
    hip_y = ANKLE_Y + LEN['shin'] * -math.sin(math.radians(a['sh_n'])) + LEN['thigh'] * -math.sin(math.radians(a['th_n']))
    r = plate_radius(kg)
    need = (r + 6 + ARM - hip_y) / (LEN['torso'] - SHOULDER_DROP)   # keep the plate off the floor
    t_min = math.degrees(math.asin(max(-1.0, min(1.0, need))))
    t0 = max(LIFT_BOTTOM['torso'], t_min)
    a['torso'] = lerp(t0, 90.0, hp)
    a['head'] = lerp(LIFT_BOTTOM['head'], 0.0, hp)
    for s in ('n', 'f'):
        a['ua_' + s] = a['fa_' + s] = -90.0
        a['ft_' + s] = 0.0
    return a


def rep_cycle(tl, speed, effort):
    up = (0.55 + 0.75 * effort) / speed
    top = 0.30 / speed
    down = 0.50 / speed
    bot = 0.34 / speed
    T = up + top + down + bot
    u = tl % T
    if u < up:
        x = u / up
        if effort > 0.3:  # sticking point in the middle
            x = x + (effort * 0.12) * math.sin(x * math.pi * 2)
        return ease_in_out(x), True
    u -= up
    if u < top:
        return 1.0, False
    u -= top
    if u < down:
        return 1.0 - ease_in_out(u / down), False
    return 0.0, False


class Ctx:
    """What an activity needs to know about its character at time t."""

    def __init__(self, ch, t, t0, prm):
        self.ch, self.t, self.t0, self.prm = ch, t, t0, prm
        self.tl = t - t0
        self.face = ch.face_at(t)
        self.x = ch.x_at(t) + ch.stand_dx * self.face
        self.kg = float(prm.get('kg', ch.default_kg(t)))
        self.seed = ch.index * 1.7


def act_idle(c):
    a = breathe(STAND, c.t, 1.0, c.seed)
    return Pose(a, hip_from_feet(a, c.x, c.face), c.face)


def act_pose(c):
    base = POSES.get(c.prm.get('pose', 'stand'), STAND)
    a = dict(base)
    a.update({k: float(v) for k, v in c.prm.get('angles', {}).items() if k in ANGLE_KEYS})
    a = breathe(a, c.t, 0.6, c.seed)
    if c.prm.get('anchor', 'feet') == 'hip' or base in (SIT, SIT_SAD, LIE):
        hy = float(c.prm.get('hip_y', 14.0 if base is not LIE else 12.0))
        hip = np.array([c.x - (40.0 if base in (SIT, SIT_SAD) else 60.0 if base is LIE else 0.0) * c.face, hy])
    else:
        hip = hip_from_feet(a, c.x, c.face)
    return Pose(a, hip, c.face, held_or_free_plate(c))


def held_or_free_plate(c, ahead=70.0):
    """Plates rest on the floor in front of characters that are not lifting."""
    if not c.ch.plate_on(c.t):
        return None
    drop = c.ch.last_drop(c.t)
    if drop is not None:
        return dict(mode='free', pos=drop, kg=c.kg)
    pos = np.array([c.x + ahead * c.face, plate_radius(c.kg)])
    return dict(mode='free', pos=pos, kg=c.kg)


def act_lift(c):
    speed = float(c.prm.get('speed', 1.0))
    effort = clamp01(float(c.prm.get('effort', 0.0)))
    phase = float(c.prm.get('phase', c.ch.index * 0.37))
    p, rising = rep_cycle(c.tl + phase, speed, effort)
    a = lift_angles(p, c.kg)
    tremble = effort * (1.0 if rising and p > 0.2 else 0.35)
    if tremble:
        a['torso'] += wobble(c.t, c.seed) * 1.6 * tremble
    a = breathe(a, c.t, 0.4, c.seed)
    hip = hip_from_feet(a, c.x, c.face)
    return Pose(a, hip, c.face, dict(mode='hand', kg=c.kg), shake=tremble * 2.0)


def act_hold(c):
    a = breathe(LIFT_TOP, c.t, 0.8, c.seed)
    tremble = float(c.prm.get('effort', 0.0))
    if tremble:
        a['torso'] += wobble(c.t, c.seed) * 1.2 * tremble
    return Pose(a, hip_from_feet(a, c.x, c.face), c.face, dict(mode='hand', kg=c.kg), shake=tremble * 1.5)


def act_max(c):
    """Slow, heavy, successful pull, then hold at the top."""
    setup = float(c.prm.get('setup', 0.35))
    dur = float(c.prm.get('dur', 1.8))
    tl = c.tl
    if tl < setup:
        p, trem = 0.0, 0.6
    elif tl < setup + dur:
        x = (tl - setup) / dur
        p = ease_in_out(x + 0.08 * math.sin(x * math.pi * 2))
        trem = 1.3 * (1 - p) + 0.4
    else:
        p, trem = 1.0, 0.25 * math.exp(-(tl - setup - dur) / 0.6)
    a = lift_angles(p, c.kg)
    a['torso'] += wobble(c.t, c.seed) * 1.8 * trem
    if p >= 1.0:
        a = breathe(a, c.t, 0.8, c.seed)
    return Pose(a, hip_from_feet(a, c.x, c.face), c.face, dict(mode='hand', kg=c.kg), shake=trem * 2.5)


def act_fail(c):
    """Strains at the bottom, the bar barely moves, then collapses to the floor."""
    attempt = float(c.prm.get('attempt', 1.1))
    tl = c.tl
    if tl < attempt:
        x = tl / attempt
        p = 0.16 * (0.5 - 0.5 * math.cos(x * math.pi * 3)) * (1 - 0.4 * x)
        a = lift_angles(p, c.kg)
        a['torso'] += wobble(c.t, c.seed) * 2.6
        return Pose(a, hip_from_feet(a, c.x, c.face), c.face, dict(mode='hand', kg=c.kg), shake=4.0)
    a0 = lift_angles(0.0, c.kg)
    start = Pose(a0, hip_from_feet(a0, c.x, c.face), c.face)
    sit = dict(SIT_SAD if tl > attempt + 1.2 else SIT)
    sit = breathe(sit, c.t, 0.7, c.seed)
    end = Pose(sit, np.array([c.x - 40.0 * c.face, 14.0]), c.face)
    k = ease_in_out((tl - attempt) / 0.45)
    pose = blend_pose(start, end, k)
    if tl > attempt + 0.9:
        pose = blend_pose(Pose(dict(SIT), end.hip, c.face), end, smooth((tl - attempt - 0.9) / 0.6))
    start_hand = joints(start)['hn']
    pose.plate = dict(mode='free', kg=c.kg,
                      pos=plate_drop_path(tl - attempt, start_hand, plate_radius(c.kg), c.face, roll=26.0))
    return pose


def act_quit(c):
    """Stands up with the bar, lets it fall, slumps."""
    tl = c.tl
    release = float(c.prm.get('release', 0.75))
    top = breathe(LIFT_TOP, c.t, 0.5, c.seed)
    top_pose = Pose(top, hip_from_feet(top, c.x, c.face), c.face, dict(mode='hand', kg=c.kg))
    if tl < release:
        return top_pose
    slump = breathe(SLUMP, c.t, 1.0, c.seed)
    s_pose = Pose(slump, hip_from_feet(slump, c.x, c.face), c.face)
    pose = blend_pose(Pose(top, top_pose.hip, c.face), s_pose, ease_in_out((tl - release) / 0.5))
    hand = joints(top_pose)['hn']
    pose.plate = dict(mode='free', kg=c.kg,
                      pos=plate_drop_path(tl - release, hand, plate_radius(c.kg), c.face, roll=48.0))
    return pose


def act_sit(c):
    a = breathe(SIT_SAD if c.prm.get('sad', True) else SIT, c.t, 0.8, c.seed)
    back = 0.0 if c.ch.set == 'bag' else 40.0
    return Pose(a, np.array([c.x - back * c.face, 14.0]), c.face, held_or_free_plate(c, 105.0))


def act_lie(c):
    a = breathe(LIE, c.t, 0.5, c.seed)
    return Pose(a, np.array([c.x + 10.0 * c.face, 12.0]), c.face, held_or_free_plate(c, 178.0))


def act_slump(c):
    a = breathe(SLUMP, c.t, 1.0, c.seed)
    return Pose(a, hip_from_feet(a, c.x, c.face), c.face, held_or_free_plate(c))


def act_celebrate(c):
    a = dict(CELEBRATE)
    w = math.sin(c.tl * 2 * math.pi * 1.6)
    a['ua_n'] += 8 * w
    a['ua_f'] -= 8 * w
    a['head'] += 4 * w
    hip = hip_from_feet(a, c.x, c.face)
    hip = hip + np.array([0.0, 16.0 * max(0.0, math.sin(c.tl * 2 * math.pi * 1.6))])
    return Pose(a, hip, c.face, held_or_free_plate(c))


def act_flex(c):
    a = breathe(FLEX, c.t, 1.0, c.seed)
    return Pose(a, hip_from_feet(a, c.x, c.face), c.face, held_or_free_plate(c))


def gait(c, run):
    moving = c.ch.moving_at(c.t)
    pace = float(c.prm.get('pace', 1.0))
    if run:
        freq = 1.55 * pace
    else:
        freq = 0.95 * pace
    if not moving and not c.prm.get('in_place', run):
        return act_idle(c)
    ph = (c.t - c.t0) * freq * 2 * math.pi
    s, co = math.sin(ph), math.cos(ph)
    a = dict(STAND)
    if run:
        a['torso'] = 76.0
        a['th_n'], a['th_f'] = -90 + 42 * s, -90 - 42 * s
        a['sh_n'] = a['th_n'] - 15 - 70 * max(0.0, -co)
        a['sh_f'] = a['th_f'] - 15 - 70 * max(0.0, co)
        a['ua_n'], a['ua_f'] = -90 - 48 * s, -90 + 48 * s
        a['fa_n'], a['fa_f'] = a['ua_n'] + 95, a['ua_f'] + 95
        a['head'] = 8.0
        bob = 10.0 * abs(co)
        hip_y = 172.0 + bob
    else:
        a['torso'] = 87.0
        a['th_n'], a['th_f'] = -90 + 24 * s, -90 - 24 * s
        a['sh_n'] = a['th_n'] - 28 * max(0.0, -co)
        a['sh_f'] = a['th_f'] - 28 * max(0.0, co)
        a['ua_n'], a['ua_f'] = -90 - 22 * s, -90 + 22 * s
        a['fa_n'], a['fa_f'] = a['ua_n'] + 12, a['ua_f'] + 12
        hip_y = 180.0 + 4.0 * math.cos(2 * ph)
    a['ft_n'] = a['ft_f'] = 0.0
    return Pose(a, np.array([c.x, hip_y]), c.face, None)


def act_walk(c):
    return gait(c, False)


def act_run(c):
    return gait(c, True)


# ---------------------------------------------------------------- desk scenes
DESK_TOP = 140.0
DESK_HIP = (-63.0, 90.0)          # hip relative to the set centre (facing right)
SEATED_LEGS = dict(th_n=-4.0, sh_n=-92.0, th_f=-4.0, sh_f=-92.0, ft_n=0.0, ft_f=0.0)
SET_LINES = [((-97, 82), (-41, 82)), ((-93, 82), (-93, 4)), ((-45, 82), (-45, 4)), ((-97, 82), (-103, 192)),
             ((-19, DESK_TOP), (97, DESK_TOP)), ((89, DESK_TOP), (89, 4))]   # chair, then desk
LAPTOP_LINES = [((22, 145), (74, 145)), ((74, 145), (88, 197))]           # keyboard, screen


def aim(p, q):
    return math.degrees(math.atan2(q[1] - p[1], q[0] - p[0]))


def reach(a, sh, elbow_to, hand_to, side):
    """Point the upper arm at elbow_to and the forearm at hand_to (local coords, facing right)."""
    ua = aim(sh, elbow_to)
    el = sh + V(ua, LEN['uarm'])
    fa = aim(el, hand_to)
    a['ua_' + side], a['fa_' + side] = ua, fa
    return el + V(fa, LEN['farm'])


def desk_pose(torso, head, legs=None):
    a = dict(STAND)
    a.update(legs or SEATED_LEGS)
    a['torso'], a['head'] = torso, head
    hip_l = np.array(DESK_HIP)
    return a, hip_l, hip_l + V(torso, LEN['torso'] - SHOULDER_DROP)


def to_world(c, p):
    return np.array([c.x + p[0] * c.face, p[1]])


def act_study(c):
    """Seated at the desk, writing in an open book; pages turn now and then."""
    speed = float(c.prm.get('speed', 1.0))
    effort = clamp01(float(c.prm.get('effort', 0.0)))
    t = c.t
    torso = 76.0 + math.sin(t * 1.7 + c.seed) * 1.0 + effort * wobble(t, c.seed) * 1.6
    head = -42.0 + math.sin(t * 0.9 + c.seed) * 2.5 + effort * wobble(t, c.seed + 1.0) * 4.0
    a, hip_l, sh = desk_pose(torso, head)
    if c.ch.desk_prop == 'laptop':           # typing, eyes on the screen
        f = 4.2 * speed
        wx = 4.0 * math.sin(t * 2 * math.pi * f + c.seed)
        wy = 2.0 * abs(math.sin(t * math.pi * f * 1.3 + c.seed))
        a['head'] = head + 20.0
        reach(a, sh, (sh[0] + 37, DESK_TOP + 7), (44 + wx, DESK_TOP + 9 + wy), 'n')
        a['ua_f'], a['fa_f'] = a['ua_n'] + 4, a['fa_n'] + 10
        return Pose(a, to_world(c, hip_l), c.face, None, shake=effort * 1.2,
                    props=[('laptop', to_world(c, (48.0, DESK_TOP + 20)), c.face)])
    f = 2.6 * speed
    wx = 6.0 * math.sin(t * 2 * math.pi * f + c.seed)
    wy = 2.5 * abs(math.sin(t * math.pi * f + c.seed))
    reach(a, sh, (sh[0] + 37, DESK_TOP + 7), (62 + wx, DESK_TOP + 8 + wy), 'n')
    a['ua_f'], a['fa_f'] = a['ua_n'] + 5, a['fa_n'] + 14
    every = float(c.prm.get('page_every', 3.0)) / max(speed, 0.2)
    u = ((t + c.seed) % every) / 0.45
    props = [('book', to_world(c, (48.0, DESK_TOP + 3)), smooth(u) if u < 1 else None, c.face)]
    return Pose(a, to_world(c, hip_l), c.face, None, shake=effort * 1.2, props=props)


def act_scroll(c):
    """Leaning back, phone up in front of the face, thumb flicking."""
    t = c.t
    a, hip_l, sh = desk_pose(100.0 + math.sin(t * 1.3 + c.seed) * 0.8, -38.0 + math.sin(t * 0.7 + c.seed) * 2.0,
                             dict(th_n=2.0, sh_n=-86.0, th_f=6.0, sh_f=-84.0, ft_n=0.0, ft_f=0.0))
    flick = 3.0 * max(0.0, math.sin(t * 2 * math.pi * 1.3 + c.seed)) ** 4
    hand = reach(a, sh, (sh[0] + 30, 150.0), (sh[0] + 58, 192.0 + flick), 'n')
    a['ua_f'], a['fa_f'] = -100.0, -92.0
    props = [('phone', to_world(c, hand + np.array([4.0, 9.0])), c.face)]
    return Pose(a, to_world(c, hip_l), c.face, None, props=props)


def act_lounge(c):
    """Slumped back in the chair, head tipped back: bored, burned out."""
    t = c.t
    a, hip_l, sh = desk_pose(112.0 + math.sin(t * 0.8 + c.seed) * 1.2, 26.0 + math.sin(t * 0.5 + c.seed) * 3.0,
                             dict(th_n=0.0, sh_n=-80.0, th_f=4.0, sh_f=-78.0, ft_n=0.0, ft_f=0.0))
    a['ua_n'], a['fa_n'], a['ua_f'], a['fa_f'] = -84.0, -92.0, -88.0, -94.0
    return Pose(a, to_world(c, hip_l), c.face)


def act_doze(c):
    """Asleep on the desk, head on one arm."""
    br = math.sin(c.t * 2 * math.pi * 0.35 + c.seed)
    a, hip_l, sh = desk_pose(38.0 + br * 1.5, -8.0 + br * 1.0)
    reach(a, sh, (sh[0] + 28, DESK_TOP + 7), (sh[0] + 48, DESK_TOP + 22), 'n')
    a['ua_f'], a['fa_f'] = -95.0, -90.0
    return Pose(a, to_world(c, hip_l), c.face)


def act_cheer(c):
    """Seated celebration: arms up, bouncing on the chair."""
    w = math.sin(c.tl * 2 * math.pi * 1.6)
    a, hip_l, sh = desk_pose(93.0, 14.0 + 4 * w)
    a['ua_n'], a['fa_n'] = 55.0 + 8 * w, 76.0
    a['ua_f'], a['fa_f'] = 125.0 - 8 * w, 104.0
    hip_l = hip_l + np.array([0.0, 5.0 * max(0.0, w)])
    return Pose(a, to_world(c, hip_l), c.face)


# ---------------------------------------------------------------- money scenes (jar)
JAR = [(20, 184), (20, 168), (4, 152), (4, 24), (16, 8), (80, 8), (92, 24), (92, 152), (76, 168), (76, 184)]
JAR_RIMS = [((14, 184), (26, 184)), ((70, 184), (82, 184))]
JAR_SCATTER = [(-8, 10), (104, 10), (-16, 26), (112, 26), (100, 42), (-4, 40), (120, 10), (-24, 10)]
JAR_OPEN = (88.0, 212.0)           # hand above the jar opening, relative to the ankle (facing right)


def ik2(sh, tgt, bend=-1.0):
    """Two-bone arm IK (local coords, facing right). bend -1 puts the elbow below the line."""
    l1, l2 = LEN['uarm'], LEN['farm']
    dx, dy = tgt[0] - sh[0], tgt[1] - sh[1]
    d = max(1e-3, min(math.hypot(dx, dy), l1 + l2 - 1e-3))
    base = math.atan2(dy, dx)
    ang = math.acos(max(-1.0, min(1.0, (l1 * l1 + d * d - l2 * l2) / (2 * l1 * d))))
    ua = base + bend * ang
    el = np.array([sh[0] + math.cos(ua) * l1, sh[1] + math.sin(ua) * l1])
    fa = math.degrees(math.atan2(tgt[1] - el[1], tgt[0] - el[0]))
    return math.degrees(ua), fa, el + V(fa, l2)


def jar_coin_top(ch, t):
    v = ch.value_at(t)[0]
    fill = max(0.0, float(v)) / ch.goal if isinstance(v, (int, float)) and ch.goal else 0.0
    return 16.0 + 10.4 * min(13, round(13 * min(fill, 1.0)))


def standing_frame(a):
    hip_l = np.array([0.0, ANKLE_Y]) - V(a['sh_n'], LEN['shin']) - V(a['th_n'], LEN['thigh'])
    return hip_l, hip_l + V(a['torso'], LEN['torso'] - SHOULDER_DROP)


def act_save(c):
    """Standing by the jar, dropping in a coin every `every` seconds."""
    every = float(c.prm.get('every', 1.3))
    p = (c.tl % every) / every
    a = breathe(STAND, c.t, 0.8, c.seed)
    hip_l, sh = standing_frame(a)
    rest = sh + np.array([6.0, -118.0])
    top = np.array(JAR_OPEN)
    if p < 0.35:
        k = ease_in_out(p / 0.35)
    elif p < 0.45:
        k = 1.0
    elif p < 0.8:
        k = 1.0 - ease_in_out((p - 0.45) / 0.35)
    else:
        k = 0.0
    ua, fa, hand = ik2(sh, rest + (top - rest) * k)
    a['ua_n'], a['fa_n'] = ua, fa
    a['head'] = -16.0 * k
    props = []
    if 0.12 < p < 0.4:
        props.append(('coin', to_world(c, hand + np.array([7.0, 4.0]))))
    elif 0.4 <= p < 0.56:
        y0, y1 = top[1] - 4, jar_coin_top(c.ch, c.t) + 4
        u = (p - 0.4) / 0.16
        props.append(('coin', to_world(c, np.array([top[0] + 4, y0 - (y0 - y1) * u * u]))))
    return Pose(a, to_world(c, hip_l), c.face, None, props=props)


def act_phone(c):
    """Standing with a phone: scrolling, or ("show": true) holding a new one up proudly."""
    a = breathe(STAND, c.t, 0.8, c.seed)
    hip_l, sh = standing_frame(a)
    if c.prm.get('show'):
        tgt = sh + np.array([54.0, 22.0 + 4.0 * math.sin(c.t * 3.0)])
        a['head'] = 12.0
    else:
        flick = 3.0 * max(0.0, math.sin(c.t * 2 * math.pi * 1.3 + c.seed)) ** 4
        tgt = sh + np.array([42.0, -38.0 + flick])
        a['head'] = -30.0
    ua, fa, hand = ik2(sh, tgt)
    a['ua_n'], a['fa_n'] = ua, fa
    return Pose(a, to_world(c, hip_l), c.face, None, props=[('phone', to_world(c, hand + np.array([4.0, 10.0])), c.face)])


# ---------------------------------------------------------------- boxing scenes (bag)
BAG_X, BAG_PIVOT_Y = 78.0, 400.0    # bag centre x and chain top, relative to the set centre (facing right)
BAG_CHAIN, BAG_LEN, BAG_W = 90.0, 150.0, 30.0
PUNCH_PATTERN = ((0.18, 'n', 0.6), (0.40, 'n', 0.6), (0.72, 'f', 1.0))   # jab, jab, cross
GUARD = dict(torso=84.0, head=-4.0, ua_n=-55.0, fa_n=85.0, ua_f=-65.0, fa_f=95.0,
             th_n=-74.0, sh_n=-96.0, th_f=-106.0, sh_f=-84.0, ft_n=0.0, ft_f=0.0)


def punch_hits(t0, speed, lo, hi):
    """(time, arm, strength) of every punch of a punch action that started at t0, inside [lo, hi]."""
    T = 1.6 / max(0.2, speed)
    k = max(0, math.floor((lo - t0) / T) - 1)
    out = []
    while True:
        base = t0 + k * T
        if base > hi:
            break
        for ph, arm, st in PUNCH_PATTERN:
            th = base + ph * T
            if lo <= th <= hi:
                out.append((th, arm, st))
        k += 1
    return out


def guard_pose(c, bounce=True):
    """Boxing guard in local coords (ankle at 0, facing right): angles, local hip."""
    a = breathe(GUARD, c.t, 0.6, c.seed)
    hip_l = np.array([0.0, ANKLE_Y]) - V(a['sh_n'], LEN['shin']) - V(a['th_n'], LEN['thigh'])
    if bounce:
        hip_l = hip_l + np.array([0.0, 3.0 * math.sin(c.t * 2 * math.pi * 1.8 + c.seed)])
    return a, hip_l


def bag_target(c, a, hip_l, deep=0.0):
    """Shoulder and fist target (local coords): the near face of the bag, just under shoulder height."""
    sh = hip_l + V(a['torso'], LEN['torso'] - SHOULDER_DROP)
    if c.ch.set == 'bag':
        tx = BAG_X - c.ch.stand_dx - BAG_W - 4.0 + deep
    else:                                   # shadow boxing: nearly full reach
        tx = sh[0] + ARM - 8.0
    return sh, np.array([tx, sh[1] - 6.0])


def throw(a, side, sh, tgt, k):
    """Blend one arm from its current angles to a punch landing on tgt."""
    ua, fa, _ = ik2(sh, tgt, -1.0)
    a['ua_' + side] = lerp_ang(a['ua_' + side], ua, k)
    a['fa_' + side] = lerp_ang(a['fa_' + side], fa, k)


def act_guard(c):
    a, hip_l = guard_pose(c)
    return Pose(a, to_world(c, hip_l), c.face)


def act_punch(c):
    """Jab, jab, cross on the bag, over and over."""
    speed = float(c.prm.get('speed', 1.0))
    e = {'n': 0.0, 'f': 0.0}
    for th, arm, st in punch_hits(c.t0, speed, c.t - 0.2, c.t + 0.15):
        u = c.t - th
        v = ease_out(1 + u / 0.12) if -0.12 <= u <= 0 else (1 - ease_in(u / 0.16) if 0 < u <= 0.16 else 0.0)
        e[arm] = max(e[arm], v)
    a, hip_l = guard_pose(c)
    a['torso'] -= 3.0 * e['f']
    sh, tgt = bag_target(c, a, hip_l)
    throw(a, 'n', sh, tgt, e['n'])
    throw(a, 'f', sh, tgt, e['f'])
    return Pose(a, to_world(c, hip_l), c.face)


def act_power(c):
    """Wind up, then one huge punch (lands 0.5 s in), then back to guard."""
    tl = c.tl
    a, hip_l = guard_pose(c, bounce=False)
    if tl < 0.38:                                   # wind up: lean back, cock the arm
        k = smooth(tl / 0.38)
        a['torso'] += 10 * k
        a['ua_n'] = lerp_ang(a['ua_n'], -140.0, k)
        a['fa_n'] = lerp_ang(a['fa_n'], 75.0, k)
        return Pose(a, to_world(c, hip_l), c.face)
    if tl < 0.5:
        k, start = ease_out((tl - 0.38) / 0.12), (GUARD['torso'] + 10, -140.0, 75.0)
    elif tl < 0.75:
        k, start = 1.0, None
    else:
        k, start = 1 - smooth((tl - 0.75) / 0.45), None
    a['torso'] = lerp(start[0] if start else GUARD['torso'], 78.0, k)
    if start:
        a['ua_n'], a['fa_n'] = start[1], start[2]
    sh, tgt = bag_target(c, a, hip_l, deep=6.0)
    throw(a, 'n', sh, tgt, k)
    return Pose(a, to_world(c, hip_l), c.face, shake=2.5 if 0.45 < tl < 0.7 else 0.0)


def act_winded(c):
    """Bent over, hands on knees, breathing hard (a small step back from the bag)."""
    br = math.sin(c.t * 2 * math.pi * 1.1 + c.seed)
    a = dict(STAND, torso=34.0 + 3.0 * br, head=36.0 + 2.0 * br, th_n=-60.0, sh_n=-106.0, th_f=-57.0, sh_f=-103.0)
    back = float(c.prm.get('back', 30.0))
    knee = np.array([-back, ANKLE_Y]) - V(a['sh_n'], LEN['shin'])
    hip_l = knee - V(a['th_n'], LEN['thigh'])
    sh = hip_l + V(a['torso'], LEN['torso'] - SHOULDER_DROP)
    ua, fa, _ = ik2(sh, knee + np.array([6.0, 16.0]))
    a['ua_n'], a['fa_n'] = ua, fa
    a['ua_f'], a['fa_f'] = ua + 4, fa - 4
    return Pose(a, to_world(c, hip_l), c.face)


# ---------------------------------------------------------------- pull-up scenes (front view)
PU_BAR_Y = 440.0          # bar height above the floor
PU_GRIP = 86.0            # hands at +-PU_GRIP from the set centre
PU_POST = 178.0           # uprights at +-PU_POST
PU_TOP = -8.0             # shoulder height (relative to the bar) at the top of a rep: chin over the bar
PU_HANG = -math.sqrt((ARM * 0.994) ** 2 - PU_GRIP ** 2)    # shoulder height in a dead hang
PU_G = 2000.0             # gravity for falling drops and bodies (px/s^2)
PU_STAND_H = ANKLE_Y + math.sqrt(LEN['shin'] ** 2 - 7.0 ** 2) + math.sqrt(LEN['thigh'] ** 2 - 15.0 ** 2)
ARM_LEG = LEN['thigh'] + LEN['shin']
_PU_CURVES = {}


def rot2(v, deg):
    r = math.radians(deg)
    c_, s_ = math.cos(r), math.sin(r)
    return np.array([v[0] * c_ - v[1] * s_, v[0] * s_ + v[1] * c_])


def bone2(a, b, l1, l2, bend):
    """Middle joint of a two-bone chain from a to b; bend +1 / -1 picks the side."""
    d = b - a
    dist = max(1e-3, min(float(math.hypot(d[0], d[1])), l1 + l2 - 1e-3))
    base = math.atan2(d[1], d[0])
    ang = math.acos(max(-1.0, min(1.0, (l1 * l1 + dist * dist - l2 * l2) / (2 * l1 * dist))))
    u = base + bend * ang
    return a + np.array([math.cos(u), math.sin(u)]) * l1


def bone2_out(a, b, l1, l2, sgn):
    """Two-bone chain bending outward (away from the body centre on side sgn)."""
    e1, e2 = bone2(a, b, l1, l2, 1.0), bone2(a, b, l1, l2, -1.0)
    return e1 if sgn * (e1[0] - e2[0]) > 0 else e2


def pu_curve(stick, hs=0.62, w=0.10):
    """Height (0 = dead hang, 1 = chin over the bar) against time (0-1) for one pull. The climb starts
    and ends slowly; `stick` stretches the time spent around the sticking point (6+ = a long grind)."""
    key = round(float(stick), 2)
    if key not in _PU_CURVES:
        h = np.linspace(0.0, 1.0, 801)
        base = 1.0 / np.maximum(np.sin(np.pi * np.clip(h, 0.004, 0.996)), 1e-3) ** 0.55
        f = base * (1.0 + key * np.exp(-((h - hs) / w) ** 2))
        tt = np.concatenate([[0.0], np.cumsum((f[1:] + f[:-1]) * 0.5 * np.diff(h))])
        _PU_CURVES[key] = (tt / tt[-1], h)
    tt, h = _PU_CURVES[key]
    return lambda u: float(np.interp(clamp01(u), tt, h))


def pu_down(u):
    """Lowering: careful at the top, faster through the middle, settling at the bottom."""
    return 1.0 - (0.5 - 0.5 * math.cos(math.pi * clamp01(u) ** 1.1))


def pu_schedule(prm):
    """Segments of a pull-up set in seconds from the action start: (start, end, kind, rep)."""
    n = max(1, int(prm.get('reps', 1)))
    up, hold = float(prm.get('up', 0.8)), float(prm.get('hold', 0.1))
    down, rest = float(prm.get('down', 0.8)), float(prm.get('rest', 0.3))
    fail, end_top = bool(prm.get('fail', False)), prm.get('finish', 'hang') == 'top'
    t = float(prm.get('lead', 0.12))
    segs = [(0.0, t, 'rest', -1)]
    for i in range(n):
        last = i == n - 1
        if last and fail:
            fu, st, sk = up * float(prm.get('fail_up', 0.6)), float(prm.get('stall', 1.0)), down * 1.25
            segs += [(t, t + fu, 'fup', i), (t + fu, t + fu + st, 'stall', i), (t + fu + st, t + fu + st + sk, 'sink', i)]
            segs.append((t + fu + st + sk, 1e9, 'rest', i))
            break
        segs.append((t, t + up, 'up', i))
        t += up
        if last and end_top:
            segs.append((t, 1e9, 'top', i))
            break
        segs += [(t, t + hold, 'hold', i), (t + hold, t + hold + down, 'down', i)]
        t += hold + down
        segs.append((t, t + rest if not last else 1e9, 'rest', i))
        t += rest
    return segs


def pu_rep_tops(prm):
    """Times (from the action start) when the chin clears the bar: one count per finished rep."""
    return [a + 0.9 * (b - a) for (a, b, kind, i) in pu_schedule(prm) if kind == 'up']


def pu_lat(t, strain, seed):
    """Sideways drift of the hanging body; bigger while grinding (one arm pulls harder)."""
    return ((1.2 + 5.0 * strain) * math.sin(t * 2 * math.pi * 0.62 + seed)
            + 2.4 * strain * math.sin(t * 2 * math.pi * 1.9 + seed * 2.1))


def pu_hang_pose(c, h, strain=0.0, trem=0.0, kick=0.0, look=0.0, top=0.0, breath=1.0, knees=0.0):
    """Front-view figure hanging from the bar. h: 0 = dead hang, 1 = chin over the bar."""
    t, x0, sd = c.t, c.x, c.seed
    shake = trem * (0.3 + strain) * (0.55 * math.sin(t * 2 * math.pi * 9.1) + 0.3 * math.sin(t * 2 * math.pi * 13.3 + 1.3)
                                     + 0.25 * math.sin(t * 2 * math.pi * 6.2 + 0.4))
    lat = pu_lat(t, strain, sd) + 0.5 * shake
    sy = PU_HANG + (PU_TOP - PU_HANG) * h + shake + breath * (1 - h) * 1.2 * math.sin(t * 2 * math.pi * 0.9 + sd)
    sh = np.array([x0 + lat, PU_BAR_Y + min(sy, PU_TOP + 6.0)])
    # the hips trail the shoulders a little and the legs a little more (pendulum lag)
    lag1 = lat - pu_lat(t - 0.12, strain, sd)
    lag2 = lat - pu_lat(t - 0.26, strain, sd)
    tor = np.array([0.9 * lag1, LEN['torso'] - SHOULDER_DROP])
    dt_ = tor / math.hypot(tor[0], tor[1])
    hip = sh - dt_ * (LEN['torso'] - SHOULDER_DROP)
    neck = hip + dt_ * LEN['torso']
    roll = 5.0 * strain * math.sin(t * 2 * math.pi * 2.3 + sd) + 1.2 * shake      # the head shakes while grinding
    head = neck + rot2(dt_, roll) * (LEN['neck'] + HEAD_R) - dt_ * (7.0 * look) + dt_ * (3.0 * top)
    j = dict(hip=hip, neck=neck, head=head, sh=sh)
    for side, sgn in (('n', 1.0), ('f', -1.0)):
        hand = np.array([x0 + sgn * PU_GRIP, PU_BAR_Y])
        j['e' + side], j['h' + side] = bone2_out(sh, hand, LEN['uarm'], LEN['farm'], sgn), hand
    # legs: crossed at the ankles when relaxed; the knees drive up while grinding
    swing = -0.22 * lag2 - 0.8 * math.degrees(math.atan2(dt_[0], dt_[1]))
    down = rot2(np.array([0.0, -1.0]), swing)
    across = np.array([-down[1], down[0]])
    cross = clamp01(1.0 - 1.6 * kick * strain - 1.2 * knees)
    for side, sgn, ph in (('n', 1.0, 0.0), ('f', -1.0, math.pi)):
        lift = math.radians(72.0) * kick * strain * max(0.0, math.sin(t * 2 * math.pi * 1.7 + ph))
        lift = max(lift, math.radians(60.0) * knees)
        knee = hip + across * (sgn * 17.0) + down * (LEN['thigh'] * math.cos(lift))
        off = -sgn * (21.0 * cross - 2.0 * (1 - cross))
        ank = knee + across * off + down * math.sqrt(LEN['shin'] ** 2 - off * off)
        j['k' + side], j['a' + side] = knee, ank
        j['t' + side] = ank + across * (sgn * 4.0) + down * 13.0
    return Pose(dict(STAND), hip, 1, j=j, fx=dict(ey=-5.0 * look + 5.0 * top, strain=strain))


def pu_stand_pose(c, x, hip_drop=0.0, arms_up=0.0, look=0.0, breath=0.0, sway=0.0, lift=0.0):
    """Front-view standing figure (after letting go of the bar). `lift` raises it off the floor."""
    t, sd = c.t, c.seed
    hb = breath * 2.6 * math.sin(t * 2 * math.pi * 0.95 + sd)
    hip = np.array([x + sway, PU_STAND_H - hip_drop + lift])
    j = {}
    for side, sgn in (('n', 1.0), ('f', -1.0)):
        ank = np.array([x + sgn * 22.0, ANKLE_Y + lift])
        # knees bend toward the camera, so in front view the legs just look shorter, a little apart
        j['k' + side] = hip + (ank - hip) * (LEN['thigh'] / ARM_LEG) + np.array([sgn * (5.0 + 0.2 * hip_drop), 0.0])
        j['a' + side], j['t' + side] = ank, ank + np.array([sgn * 7.0, -5.0])
    sh = hip + np.array([0.0, LEN['torso'] - SHOULDER_DROP + hb])
    neck = hip + np.array([0.0, LEN['torso'] + hb])
    head = neck + np.array([0.0, LEN['neck'] + HEAD_R - 7.0 * look])
    j.update(hip=hip, neck=neck, head=head, sh=sh)
    for side, sgn in (('n', 1.0), ('f', -1.0)):
        # hands go from hanging in an A to overhead along a straight line, so the elbows fold on the way
        low_ = sh + np.array([sgn * math.cos(math.radians(-62.0)), math.sin(math.radians(-62.0))]) * ARM * 0.95
        high = sh + np.array([sgn * math.cos(math.radians(62.0)), math.sin(math.radians(62.0))]) * ARM * 0.99
        hand = low_ + (high - low_) * arms_up
        hand[0] -= sgn * 16.0 * math.sin(math.pi * clamp01(arms_up))     # mid-swing the arms pass in front of the body
        j['e' + side], j['h' + side] = bone2_out(sh, hand, LEN['uarm'], LEN['farm'], sgn), hand
    return Pose(dict(STAND), hip, 1, j=j, fx=dict(ey=-5.0 * look, strain=0.0))


def act_ready(c):
    """Standing under the bar, front view. hype (0-1): bouncing on the toes, shaking out the arms;
    look (0-1): head down, tired."""
    hype, look, t = float(c.prm.get('hype', 0.0)), float(c.prm.get('look', 0.0)), c.t
    b = abs(math.sin(t * 2 * math.pi * 1.7 + c.seed))
    return pu_stand_pose(c, c.x, hip_drop=hype * 6.0 * (1 - b), arms_up=hype * (0.12 + 0.08 * math.sin(t * 2 * math.pi * 1.7 + 1.0)),
                         look=look, breath=1.0, sway=hype * 3.0 * math.sin(t * 2 * math.pi * 0.85 + c.seed),
                         lift=hype * 6.0 * b)


def pu_mount_info(c):
    """Jump height and flight time for catching the bar from a standing reach."""
    hands = pu_stand_pose(Ctx(c.ch, c.t0, c.t0, {}), c.x, arms_up=1.0).j['hn'][1]
    need = max(4.0, PU_BAR_Y - float(hands))
    return need, math.sqrt(2.0 * need / PU_G)


def act_mount(c):
    """From standing under the bar: dip, jump, catch the bar and settle into a dead hang (front view)."""
    tl, look = c.tl, float(c.prm.get('look', 0.1))
    need, tp = pu_mount_info(c)
    dip, push = 0.22, 0.12
    if tl < dip:                                    # dip
        return pu_stand_pose(c, c.x, hip_drop=30.0 * smooth(tl / dip))
    if tl < dip + push:                             # drive up through the legs, arms swing up
        k = smooth((tl - dip) / push)
        return pu_stand_pose(c, c.x, hip_drop=30.0 * (1 - k), arms_up=0.8 * k)
    u = tl - dip - push
    if u < tp:                                      # flight up to the bar
        v0 = PU_G * tp
        return pu_stand_pose(c, c.x, arms_up=0.8 + 0.2 * smooth(u / tp), lift=v0 * u - 0.5 * PU_G * u * u)
    w = u - tp                                      # caught it: settle into the hang with a small bounce
    hang = pu_hang_pose(c, 0.07 * math.exp(-w / 0.16) * abs(math.sin(w * 2 * math.pi * 2.4)), look=look * smooth(w / 0.6))
    if w < 0.2:
        src = pu_stand_pose(Ctx(c.ch, c.t, c.t0, {}), c.x, arms_up=1.0, lift=need).j
        k = smooth(w / 0.2)
        j = {key: src[key] + (hang.j[key] - src[key]) * k for key in hang.j}
        return Pose(dict(STAND), j['hip'], 1, j=j, fx=hang.fx)
    return hang


def act_hang(c):
    """Dead hang from the bar (front view). `look` drops the head."""
    return pu_hang_pose(c, 0.0, look=float(c.prm.get('look', 0.4)) * smooth(c.tl / 0.6))


def act_pullup(c):
    """Pull-ups from a dead hang (front view). Params: reps, up, hold, down, rest, lead, stick (0-8),
    tremble (px), kick (0-1), kip (0-1, knees swing up on every pull: fast, hyped reps), fail (the last rep
    stalls and sinks back), finish ("hang" or "top"), look, count (+1 per rep, or any step such as -8)."""
    prm, tl = c.prm, c.tl
    segs = pu_schedule(prm)
    a, b, kind, i = segs[-1]
    for sg in segs:
        if sg[0] <= tl < sg[1]:
            a, b, kind, i = sg
            break
    u = (tl - a) / (b - a) if b < 1e8 else 0.0
    stick, trem = float(prm.get('stick', 0.0)), float(prm.get('tremble', 0.0))
    kick, look = float(prm.get('kick', 0.0)), float(prm.get('look', 0.25))
    kip = float(prm.get('kip', 0.0))
    knees = kip * math.sin(math.pi * clamp01(u / 0.7)) if kind == 'up' else 0.0
    sk = clamp01(stick / 4.0)
    hf = float(prm.get('fail_h', 0.52))
    top, lk, strain = 0.0, 0.0, 0.0
    if kind == 'up':
        h = pu_curve(stick)(u)
        strain = sk * math.exp(-((h - 0.62) / 0.2) ** 2) + 0.15 * sk
        top = smooth((h - 0.75) / 0.25)
    elif kind in ('hold', 'top'):
        h, top = 1.0, 1.0
        strain = 0.25 * sk + (0.1 if kind == 'top' else 0.0)
    elif kind == 'down':
        h = pu_down(u)
        top, strain = smooth((h - 0.6) / 0.4), 0.1 * sk
    elif kind == 'fup':
        h, strain = hf * pu_curve(0.0)(u), sk * smooth(u)
    elif kind == 'stall':
        h = hf - 0.07 * smooth(u) + 0.03 * math.sin(u * math.pi * 3.0) * (1 - u)
        strain = 1.0
    elif kind == 'sink':
        h, strain = (hf - 0.07) * pu_down(u), 1.0 - smooth(u)
    else:                                   # rest: dead hang; the head drops with fatigue
        since = tl - a
        h = 0.03 * math.exp(-since / 0.16) * abs(math.sin(since * 2 * math.pi * 2.6))
        lk = look * smooth(since / 0.5)
    return pu_hang_pose(c, h, strain=clamp01(strain), trem=trem, kick=kick, look=lk, top=top, knees=knees)


def pu_drop_info(ch, t0, prm):
    """Release pose, toe height and fall time for a drop that starts at t0."""
    top0 = prm.get('from', 'hang') == 'top'
    p0 = pu_hang_pose(Ctx(ch, t0, t0, {}), 1.0 if top0 else 0.0, top=1.0 if top0 else 0.0)
    low = min(p0.j['tn'][1], p0.j['tf'][1])
    return p0, low, math.sqrt(2.0 * max(1.0, low - 2.0) / PU_G)


def act_drop(c):
    """Let go of the bar, drop to the floor, absorb the landing, then stand there gasping (front view).
    Params: from ("hang" or "top"), look (head down at the end, 0.8)."""
    tl = c.tl
    p0, low, tf_ = pu_drop_info(c.ch, c.t0, c.prm)
    look = float(c.prm.get('look', 0.8))
    if tl < tf_:
        fall = 0.5 * PU_G * tl * tl
        k = smooth(tl / tf_)
        src = {key: v - np.array([0.0, fall]) for key, v in p0.j.items()}
        dst = pu_stand_pose(c, c.x, arms_up=1.0 - 0.8 * k, lift=max(0.0, low - fall - 3.0)).j
        j = {key: src[key] + (dst[key] - src[key]) * k for key in dst}
        return Pose(dict(STAND), j['hip'], 1, j=j, fx=dict(ey=lerp(p0.fx['ey'], 0.0, k), strain=0.0))
    land = tl - tf_
    comp = 52.0 * (smooth(land / 0.09) if land < 0.09 else math.exp(-(land - 0.09) / 0.32))
    sway = 7.0 * math.exp(-land / 0.6) * math.sin(land * 2 * math.pi * 1.3)
    return pu_stand_pose(c, c.x, hip_drop=comp, arms_up=0.2 * (1 - smooth(land / 0.3)),
                         look=look * smooth((land - 0.3) / 0.8), breath=smooth((land - 0.2) / 0.6), sway=sway)


ACTS = dict(idle=act_idle, stand=act_idle, lift=act_lift, hold=act_hold, max=act_max, fail=act_fail,
            quit=act_quit, sit=act_sit, lie=act_lie, slump=act_slump, celebrate=act_celebrate,
            flex=act_flex, walk=act_walk, run=act_run, pose=act_pose, study=act_study, scroll=act_scroll,
            lounge=act_lounge, doze=act_doze, cheer=act_cheer, save=act_save, phone=act_phone,
            guard=act_guard, punch=act_punch, power=act_power, winded=act_winded,
            hang=act_hang, pullup=act_pullup, drop=act_drop, ready=act_ready, mount=act_mount)
ACT_BLEND = dict(fail=0.25, quit=0.35, max=0.35, lift=0.35, walk=0.25, run=0.25, lie=0.75, sit=0.6,
                 study=0.45, scroll=0.5, lounge=0.6, doze=0.7, cheer=0.3, guard=0.3, punch=0.3, power=0.2,
                 winded=0.5, hang=0.4, pullup=0.25, drop=0.0, ready=0.4, mount=0.15)
GROUNDED = ('lie', 'sit')   # getting up from these takes longer


# ---------------------------------------------------------------- story
class Character:
    def __init__(self, story, index, d):
        self.story, self.index = story, index
        self.id = d.get('id', d.get('name', 'c%d' % index)).lower()
        self.name = d.get('name', self.id.upper())
        col = d.get('color') or PALETTE.get(self.name.upper()) or EXTRA_COLORS[index % len(EXTRA_COLORS)]
        self.color = hex_rgb(col)
        self.unit = d.get('unit', '')
        self.prefix = d.get('prefix', '')
        self.show_label = d.get('label', True)
        self.set = d.get('set')                     # "desk" (study scenes) or "jar" (savings scenes)
        self.goal = float(d.get('goal', 100000))    # jar: the value that fills it
        self.desk_prop = d.get('prop', 'book')      # desk: "book" or "laptop"
        self.stand_dx = {'jar': -40.0, 'bag': -63.0}.get(self.set, 0.0)
        self.value_y, self.name_y = {'desk': (380.0, 328.0), 'pullup': (PU_BAR_Y + 215.0, PU_BAR_Y + 168.0)}.get(
            self.set, (VALUE_Y, NAME_Y))
        self.eye_col = hex_rgb(d['eyes']) if d.get('eyes') else None      # glowing eyes in a ring head
        self.aura_col = hex_rgb(d['aura_color']) if d.get('aura_color') else self.color
        self.blood_col = hex_rgb(d.get('blood', '#D8101C'))
        self.bleed = [(-1e9, float(d.get('bleed', 0.0)), 0.0)]
        self.nose = [(-1e9, 0.0, 0.0)]
        self.eyes = [(-1e9, float(d.get('eyes_glow', 1.0)), 0.0)]
        self.drips = []
        self.battery = bool(d.get('battery', False))     # the value is a charge (0-100) shown as a battery
        self.station = bool(d.get('station', True))      # pull-up scenes: draw the bar and uprights
        self.set_glow = float(d.get('set_glow', 0.35))   # set brightness while the figure is faded out
        self.x0 = float(d['x']) if 'x' in d else None
        self.face0 = int(d.get('face', 1))
        self.kg0 = float(d.get('kg', d.get('value', 60) if self._kg_unit() else 60))
        self.plate0 = d.get('plate', self._kg_unit())
        self.acts = [(-1e9, d.get('do', 'idle'), dict(d.get('params', {})))]
        self.values = [(-1e9, d.get('value', ''), d.get('value', ''))]
        self.alpha = [(-1e9, float(d.get('alpha', 1.0)), 0.0)]
        self.dim = [(-1e9, 0.0, 0.0)]
        self.aura = [(-1e9, float(d.get('aura', 0.06)), 0.0)]
        self.says, self.tags = [], []
        self.moves = []
        self.plates = [(-1e9, bool(self.plate0))]
        self.drops = []

    def _kg_unit(self):
        return self.unit.upper() in ('KG', 'LBS', 'LB')

    # ---- tracks
    def x_at(self, t):
        x = self.x0
        for (t0, xa, xb, dur) in self.moves:
            if t < t0:
                break
            x = xb if t >= t0 + dur else lerp(xa, xb, (t - t0) / dur if dur > 0 else 1)
        return x

    def moving_at(self, t):
        for (t0, xa, xb, dur) in self.moves:
            if t0 <= t < t0 + dur and abs(xb - xa) > 1:
                return True
        return False

    def face_at(self, t):
        f = self.face0
        for (t0, xa, xb, dur) in self.moves:
            if t < t0:
                break
            if abs(xb - xa) > 1:
                f = 1 if xb > xa else -1
            if t >= t0 + dur and self._face_after.get(t0) is not None:
                f = self._face_after[t0]
        return f

    def default_kg(self, t):
        v = self.value_at(t)[0]
        try:
            return float(v) if self._kg_unit() else self.kg0
        except (TypeError, ValueError):
            return self.kg0

    def plate_on(self, t):
        on = False
        for (t0, v) in self.plates:
            if t >= t0:
                on = v
        return on

    def last_drop(self, t):
        """Where the plate rests after the latest drop before t (None if never dropped)."""
        best = None
        for (t0, fn) in self.drops:
            if t0 <= t:
                best = fn(t)
        return best

    def value_at(self, t):
        cur = self.values[0][2]
        tween = 1.0
        prev = cur
        for (t0, a, b) in self.values:
            if t < t0:
                break
            prev, cur = a, b
            tween = clamp01((t - t0) / 0.5)
        if isinstance(cur, (int, float)) and isinstance(prev, (int, float)) and tween < 1:
            v = lerp(float(prev), float(cur), ease_out(tween))
            return v, tween, prev, cur
        return cur, 1.0, prev, cur

    def track(self, lst, t):
        v = lst[0][1]
        for (t0, target, dur) in lst[1:]:
            if t < t0:
                break
            start = self._track_val(lst, t0)
            v = target if dur <= 0 or t >= t0 + dur else lerp(start, target, smooth((t - t0) / dur))
        return v

    def _track_val(self, lst, t):
        v = lst[0][1]
        for (t0, target, dur) in lst[1:]:
            if t0 >= t:
                break
            v = target if dur <= 0 or t >= t0 + dur else lerp(v, target, smooth((t - t0) / dur))
        return v

    def bag_angle(self, t):
        acts = sorted(self.acts, key=lambda a: a[0])
        ang = 0.0
        for i, (t0, name, prm) in enumerate(acts):
            end = acts[i + 1][0] if i + 1 < len(acts) else 1e9
            if name == 'punch':
                for th, arm, st in punch_hits(t0, float(prm.get('speed', 1.0)), max(t - 2.5, t0), min(t, end)):
                    u = t - th
                    ang += 5.0 * st * math.exp(-u / 0.6) * math.sin(2 * math.pi * 1.15 * u)
            elif name == 'power' and t0 + 0.5 <= t < t0 + 4.0:
                u = t - (t0 + 0.5)
                ang += 22.0 * math.exp(-u / 0.9) * math.sin(2 * math.pi * 0.9 * u)
        return ang

    def pose_at(self, t):
        i = 0
        for j, (t0, _, _) in enumerate(self.acts):
            if t0 <= t:
                i = j
        t0, name, prm = self.acts[i]
        pose = ACTS[name](Ctx(self, t, t0, prm))
        bl = float(prm.get('blend', ACT_BLEND.get(name, 0.35)))
        if i > 0 and self.acts[i - 1][1] in GROUNDED + ('fail',) and 'blend' not in prm:
            bl = max(bl, 0.7)
        if i > 0 and t - t0 < bl:
            pt0, pname, pprm = self.acts[i - 1]
            prev = ACTS[pname](Ctx(self, t, pt0, pprm))
            k = (t - t0) / bl
            if pname == 'lie' and name not in GROUNDED:
                # get up through a sitting pose: lie -> sit up -> stand
                c = Ctx(self, t, t0, pprm)
                mid = Pose(dict(SIT), np.array([c.x - 40.0 * c.face, 14.0]), c.face, prev.plate)
                pose = blend_pose(prev, mid, smooth(k * 2)) if k < 0.5 else blend_pose(mid, pose, smooth(k * 2 - 1))
            else:
                pose = blend_pose(prev, pose, smooth(k))
        if pose.plate is not None and pose.plate.get('mode') == 'hand' and not self.plate_on(t):
            pose.plate = None
        return pose


class Story:
    def __init__(self, path):
        self.path = os.path.abspath(path)
        self.dir = os.path.dirname(self.path)
        with open(path) as f:
            d = json.load(f)
        self.raw = d
        meta = d.get('meta', {})
        self.fps = int(meta.get('fps', 30))
        self.duration = float(meta.get('duration', 30))
        self.audio = d.get('audio', {})
        self.beats, self.bars, self.hits = self._load_beats()
        cast = d.get('cast', [])
        self.cast = [Character(self, i, c) for i, c in enumerate(cast)]
        n = len(self.cast)
        sp = min(SPACING, 840.0 / max(1, n - 1)) if n > 1 else 0
        for i, ch in enumerate(self.cast):
            if ch.x0 is None:
                ch.x0 = (i - (n - 1) / 2.0) * sp
            ch._face_after = {}
        self.by_id = {c.id: c for c in self.cast}
        self.titles = []          # (t, text, tint rgb or None, style)
        self.subs = []            # (t, text)
        self.cams = []            # (t, target dict)
        self.shakes, self.flashes, self.pulses = [], [], []
        self.hearts = []          # (t, bpm, gain): heartbeat sound
        self.end = None
        self.cues = []            # sound cues (t, kind, pan, gain)
        self._parse(d.get('timeline', []))
        self._coin_cues()
        self._build_camera()
        self._punch_cues()
        self._rep_counts()
        self._pullup_cues()
        self._blood()
        self._heart_cues()

    # ---- time references: 12.5, "b17", "bar5", "bar5+2", "hit3"
    def T(self, v):
        if isinstance(v, (int, float)):
            return float(v)
        s = str(v).strip().lower()
        m = re.fullmatch(r'(b|bar|hit)(\d+(?:\.\d+)?)(?:\+(\d+(?:\.\d+)?))?', s)
        if m:
            kind, n, plus = m.group(1), float(m.group(2)), float(m.group(3) or 0)
            if kind == 'hit':
                if not self.hits:
                    raise ValueError('story uses %s but there are no hits (run beats.py)' % v)
                return self.hits[int(n) - 1]
            if not self.beats:
                raise ValueError('story uses %s but no beats are known (audio.beats or audio.bpm)' % v)
            idx = (n - 1) * 4 + plus if kind == 'bar' else n - 1 + plus
            if kind == 'bar' and self.bars:
                base = self.bars[min(int(n) - 1, len(self.bars) - 1)]
                return base + plus * self.beat_len()
            return self._beat_time(idx)
        return float(s.rstrip('s'))

    def beat_len(self):
        if len(self.beats) > 1:
            return float(np.median(np.diff(self.beats)))
        return 0.5

    def _beat_time(self, idx):
        b = self.beats
        i = int(math.floor(idx))
        fr = idx - i
        if i < 0:
            return b[0] + idx * self.beat_len()
        if i >= len(b) - 1:
            return b[-1] + (idx - (len(b) - 1)) * self.beat_len()
        return b[i] + (b[i + 1] - b[i]) * fr

    def _load_beats(self):
        a = self.audio
        if a.get('beats'):
            p = os.path.join(self.dir, a['beats'])
            with open(p) as f:
                bj = json.load(f)
            off = -float(a.get('music_start', 0.0))
            beats = [x + off for x in bj.get('beats', [])]
            bars = [x + off for x in bj.get('downbeats', [])]
            hits = [x + off for x in bj.get('hits', [])]
            return beats, bars, hits
        if a.get('bpm'):
            bl = 60.0 / float(a['bpm'])
            first = float(a.get('first_beat', 0.0)) - float(a.get('music_start', 0.0))
            beats = [first + i * bl for i in range(int((self.duration + 10) / bl) + 2)]
            return beats, beats[::4], []
        return [], [], []

    # ---- timeline
    def _parse(self, events):
        evs = []
        for e in events:
            e = dict(e)
            e['_t'] = self.T(e.get('t', 0))
            evs.append(e)
        evs.sort(key=lambda e: e['_t'])
        last_title_tint = None
        for e in evs:
            t = e['_t']
            if 'title' in e:
                tint = self._tint(e.get('tint'))
                self.titles.append((t, e['title'], tint, e.get('style', 'title')))
                self.cues.append((t, 'title', 0.0, 1.0))
                last_title_tint = tint
            if 'sub' in e:
                self.subs.append((t, e['sub']))
            if 'cam' in e:
                self.cams.append((t, dict(e['cam'])))
            if 'shake' in e:
                self.shakes.append((t, float(e['shake'])))
            if 'heart' in e:
                self.hearts.append((t, float(e['heart']), float(e.get('heart_gain', 0.8))))
            if 'flash' in e:
                self.flashes.append((t, float(e['flash']), hex_rgb(e.get('flash_color', '#ffffff'))))
                if e.get('flash_sfx', 'hit'):
                    self.cues.append((t, e.get('flash_sfx', 'hit'), 0.0, 0.8))
            if 'pulse' in e:
                self._add_pulses(t, e['pulse'], float(e.get('pulse_strength', 0.22)),
                                 self.T(e['pulse_until']) if 'pulse_until' in e else self.duration)
            if 'sfx' in e:
                for kind in ([e['sfx']] if isinstance(e['sfx'], str) else e['sfx']):
                    self.cues.append((t, kind, 0.0, float(e.get('sfx_gain', 1.0))))
            if 'end' in e:
                self.end = (t, e['end'], self._tint(e.get('tint', '#FFD23F')), e.get('end_sub', ''))
                if e.get('end_sfx', True):
                    self.cues.append((t - 1.2, 'riser', 0.0, 1.0))
                    self.cues.append((t, 'boom', 0.0, 1.0))
            if 'who' in e:
                ids = e['who']
                if ids == 'all':
                    chars = self.cast
                else:
                    ids = [ids] if isinstance(ids, str) else ids
                    chars = [self.by_id[i.lower()] for i in ids]
                for ch in chars:
                    self._char_event(ch, t, e)

    def _seen(self, ch, t):
        """1 while the character is in the shot, easing down to 0.3 off screen (quieter off-screen sounds)."""
        cam = self.cam_at_raw(t)
        half = 540.0 / max(0.2, cam['zoom'])
        d = abs(ch.x_at(t) - cam['x'])
        return 0.3 + 0.7 * clamp01((1.05 * half - d) / (0.3 * half))

    def _punch_cues(self):
        """A thud for every punch on the bag; a whoosh and an impact for a power punch."""
        for ch in self.cast:
            acts = sorted(ch.acts, key=lambda a: a[0])
            pan = clamp01((ch.x0 + 540) / 1080) * 2 - 1
            for i, (t0, name, prm) in enumerate(acts):
                end = min(acts[i + 1][0] if i + 1 < len(acts) else self.duration, self.duration)
                if name == 'punch':
                    for th, arm, st in punch_hits(t0, float(prm.get('speed', 1.0)), max(0.0, t0), end):
                        self.cues.append((th, 'punch', pan, (0.3 + 0.2 * st) * self._seen(ch, th)))
                elif name == 'power':
                    self.cues.append((t0 + 0.36, 'whoosh', pan, 0.6))
                    self.cues.append((t0 + 0.5, 'impact', pan, 1.0))

    def _rep_counts(self):
        """Pull-up sets count their own reps: +1 each time the chin clears the bar."""
        for ch in self.cast:
            acts = sorted(ch.acts, key=lambda a: a[0])
            incs = []
            for i, (t0, name, prm) in enumerate(acts):
                step = prm.get('count', True)
                step = 1.0 if step is True else float(step or 0.0)
                if name != 'pullup' or step == 0.0:
                    continue
                end = acts[i + 1][0] if i + 1 < len(acts) else self.duration
                snd = (prm.get('tick_sfx', 'tick'), float(prm.get('tick_gain', 0.35)))
                incs += [(t0 + tt, step, snd) for tt in pu_rep_tops(prm) if t0 + tt < end]
            if not incs:
                continue
            evs = [(t, 0, b, None) for (t, a, b) in ch.values[1:]] + [(t, 1, st, snd) for (t, st, snd) in incs]
            evs.sort(key=lambda e: (e[0], e[1]))
            v = ch.values[0][2]
            vals = [ch.values[0]]
            pan = clamp01((ch.x0 + 540) / 1080) * 2 - 1
            for t, kind, b, snd in evs:
                if kind == 0:
                    nv = b
                elif isinstance(v, (int, float)):
                    nv = v + b
                    nv = int(nv) if float(nv).is_integer() else nv
                    if ch.battery:
                        nv = max(0, min(100, nv))
                else:
                    nv = v
                vals.append((t, v, nv))
                v = nv
                if kind == 1 and snd[0]:
                    self.cues.append((t, snd[0], pan, snd[1]))
            ch.values = vals

    def _pullup_cues(self):
        """A breath on every pull, a strain on slow ones, a creaking bar on hard grinds, the landing."""
        for ch in self.cast:
            acts = sorted(ch.acts, key=lambda a: a[0])
            pan = clamp01((ch.x0 + 540) / 1080) * 2 - 1
            for i, (t0, name, prm) in enumerate(acts):
                end = acts[i + 1][0] if i + 1 < len(acts) else self.duration
                if name == 'pullup':
                    stick = min(float(prm.get('stick', 0.0)), 6.0)
                    for (a, b, kind, k) in pu_schedule(prm):
                        ta = t0 + a
                        if ta >= end:
                            break
                        if kind in ('up', 'fup'):
                            self.cues.append((ta, 'breath', pan, 0.35 + 0.08 * stick))
                            if b - a >= 1.4 or kind == 'fup':
                                self.cues.append((ta + 0.1, 'strain', pan, 0.5 + 0.06 * stick))
                            if stick >= 2.0 and ta + 0.55 * (b - a) < end:
                                self.cues.append((ta + 0.55 * (b - a), 'creak', pan, 0.45))
                        elif kind == 'stall':
                            self.cues.append((ta + 0.1, 'creak', pan, 0.55))
                elif name == 'drop':
                    _, low, tf_ = pu_drop_info(ch, t0, prm)
                    if t0 + tf_ < self.duration:
                        if max(v for _, v, _ in ch.bleed) > 0:      # landing in the blood pool
                            self.cues.append((t0 + tf_, 'splash', pan, 1.0))
                        self.cues.append((t0 + tf_, 'thud', pan, 0.5))

    def _drip_from(self, ch, t, side):
        """Where a drop leaves the body at time t: the elbow while hanging, the hand once standing."""
        act = None
        for (t0, name, prm) in ch.acts:
            if t0 <= t:
                act = (t0, name, prm)
        if act is None:
            return None
        t0, name, prm = act
        pose = ch.pose_at(t)
        if pose.j is None:
            return None
        if name == 'drop':
            _, low, tf_ = pu_drop_info(ch, t0, prm)
            if t - t0 < tf_ + 0.15:
                return None                         # in the air, or just landing
            return 'h' + side, pose.j['h' + side] - np.array([0.0, 6.0])
        return 'e' + side, pose.j['e' + side] - np.array([0.0, 7.0])

    def _blood(self):
        """Plan every drop of blood: drips from the elbows (hanging) or the hands (standing), and the
        splash when the feet land in the pool. Each drop is a dict(te, td, tl, side, src, p, v, size, form)."""
        for ch in self.cast:
            if ch.set != 'pullup' or max(v for _, v, _ in ch.bleed) <= 0.0:
                continue
            rng = np.random.default_rng(31 + ch.index)
            drops = []
            step = 1.0 / 60.0
            for side in ('n', 'f'):
                acc, tt = float(rng.random()), 0.0
                while tt < self.duration:
                    b = ch.track(ch.bleed, tt)
                    if b > 0.04:
                        acc += 3.0 * min(b, 1.3) * step * (0.6 + 0.8 * float(rng.random()))
                        if acc >= 1.0:
                            acc -= 1.0
                            td = tt + 0.22
                            src = self._drip_from(ch, td, side) if td < self.duration else None
                            if src is not None:
                                p = src[1]
                                drops.append(dict(te=tt, td=td, tl=td + math.sqrt(2.0 * max(1.0, p[1]) / PU_G),
                                                  side=side, src=src[0], p=p, v=(float(rng.normal(0.0, 8.0)), 0.0),
                                                  size=0.75 + 0.5 * float(rng.random()), form=True))
                    tt += step
            for (t0, name, prm) in ch.acts:          # the feet land in the pool: a splash
                if name != 'drop':
                    continue
                _, low, tf_ = pu_drop_info(ch, t0, prm)
                tland = t0 + tf_
                for k in range(14):
                    sgn = 1.0 if k % 2 else -1.0
                    p = np.array([ch.x_at(tland) + sgn * 22.0 + float(rng.normal(0.0, 6.0)), 4.0])
                    vx, vy = sgn * float(rng.uniform(40, 230)), float(rng.uniform(150, 430))
                    drops.append(dict(te=tland, td=tland, tl=tland + (vy + math.sqrt(vy * vy + 2 * PU_G * p[1])) / PU_G,
                                      side='s', src=None, p=p, v=(vx, vy), size=0.45 + 0.45 * float(rng.random()),
                                      form=False))
            drops.sort(key=lambda d: d['te'])
            ch.drips = drops
            pan = clamp01((ch.x0 + 540) / 1080) * 2 - 1
            for i, d in enumerate(drops):
                if d['form'] and i % 3 == 0 and d['tl'] < self.duration:
                    self.cues.append((d['tl'], 'drip', pan, 0.08 + 0.10 * float(rng.random())))

    def _heart_cues(self):
        """Heartbeats at the given BPM until the next "heart" event (0 = silence)."""
        hs = sorted(self.hearts)
        for i, (t, bpm, gain) in enumerate(hs):
            end = hs[i + 1][0] if i + 1 < len(hs) else self.duration
            if bpm <= 0:
                continue
            k = 0
            while t + k * 60.0 / bpm < end - 0.05:
                self.cues.append((t + k * 60.0 / bpm, 'heartbeat', 0.0, gain))
                k += 1

    def _coin_cues(self):
        """A small clink each time a saving character's coin lands in the jar."""
        for ch in self.cast:
            acts = sorted(ch.acts, key=lambda a: a[0])
            pan = clamp01((ch.x0 + 540) / 1080) * 2 - 1
            for i, (t0, name, prm) in enumerate(acts):
                if name != 'save':
                    continue
                every = float(prm.get('every', 1.3))
                end = min(acts[i + 1][0] if i + 1 < len(acts) else self.duration, self.duration)
                first = t0 + 0.55 * every
                if first < 0:
                    first += math.ceil(-first / every) * every
                tc = first
                while tc < end:
                    self.cues.append((tc, 'coin', pan, 0.35))
                    tc += every

    def _add_pulses(self, t, spec, strength, until):
        if spec in ('beats', 'beat'):
            times = self.beats
        elif spec in ('bars', 'bar'):
            times = self.bars
        elif spec in ('hits', 'hit'):
            times = self.hits
        elif isinstance(spec, list):
            times = [self.T(x) for x in spec]
        else:
            times = [t]
        for x in times:
            if t <= x <= until:
                self.pulses.append((x, strength))

    def _tint(self, v):
        if v is None:
            return None
        if isinstance(v, str) and v.lower() in self.by_id:
            return self.by_id[v.lower()].color
        return hex_rgb(v)

    def _char_event(self, ch, t, e):
        pan = clamp01((ch.x0 + 540) / 1080) * 2 - 1
        if 'x' in e or 'to' in e:
            target = float(e.get('to', e.get('x')))
            xa = ch.x_at(t)
            spd = float(e.get('speed', 150.0 if e.get('do') != 'run' else 330.0))
            dur = float(e.get('dur', abs(target - xa) / spd if e.get('do') in ('walk', 'run') else 0.0))
            ch.moves.append((t, xa, target, dur))
            ch.moves.sort(key=lambda m: m[0])
            if 'face' in e:
                ch._face_after[t] = int(e['face'])
        elif 'face' in e:
            ch.moves.append((t, ch.x_at(t), ch.x_at(t), 0.0))
            ch._face_after[t] = int(e['face'])
        if 'set' in e:
            cur = ch.value_at(t)[3]
            ch.values.append((t, cur, e['set']))
            ch.values.sort(key=lambda v: v[0])
            new = e['set']
            num = isinstance(new, (int, float)) and isinstance(cur, (int, float))
            if ch.set == 'jar' and num:
                kind = 'drain' if new < cur else ('kaching' if new >= ch.goal > cur else 'coin')
                self.cues.append((t, kind, pan, 0.8))
            elif ch._kg_unit() and num and new > cur * 1.5:
                self.cues.append((t, 'load', pan, 0.9))
            else:
                self.cues.append((t, 'tick', pan, 0.6))
        if 'do' in e:
            prm = {k: v for k, v in e.items() if k not in ('t', '_t', 'who', 'do', 'say', 'tag', 'set')}
            if 'kg' in e:
                prm['kg'] = float(e['kg'])
            name = e['do']
            if name not in ACTS:
                raise ValueError('unknown action "%s" (known: %s)' % (name, ', '.join(sorted(ACTS))))
            ch.acts.append((t, name, prm))
            ch.acts.sort(key=lambda a: a[0])
            if 'tag' not in e:
                ch.tags.append((t, ''))       # a new action clears the old status tag
                ch.tags.sort(key=lambda v: v[0])
            if name in ('lift', 'hold', 'max', 'fail', 'quit'):
                ch.plates.append((t, True))
            if name == 'fail':
                att = float(prm.get('attempt', 1.1))
                self.cues.append((t, 'strain', pan, 0.8))
                self.cues.append((t + att + 0.1, 'thud', pan, 1.0))
                self._add_drop(ch, t, att, prm, roll=26.0)
                ch.dim.append((t + att + 0.6, float(prm.get('dim', 0.55)), 0.6))
                ch.dim.sort(key=lambda v: v[0])
            elif name == 'quit':
                rel = float(prm.get('release', 0.75))
                self._add_drop(ch, t, rel, prm, roll=48.0)
                ch.dim.append((t + rel + 0.5, float(prm.get('dim', 0.45)), 0.6))
                ch.dim.sort(key=lambda v: v[0])
            elif name == 'max':
                setup, dur = float(prm.get('setup', 0.35)), float(prm.get('dur', 1.8))
                self.cues.append((t + 0.1, 'riser', pan, 0.7))
                self.cues.append((t + setup + dur, 'impact', pan, 1.0))
                ch.aura.append((t + setup + dur, float(prm.get('aura', 0.30)), 0.4))
                ch.aura.sort(key=lambda v: v[0])
            elif name in ('walk', 'run'):
                self.cues.append((t, 'whoosh', pan, 0.4))
        if 'say' in e:
            ch.says.append((t, e['say'], float(e.get('say_dur', 1.6))))
            self.cues.append((t, 'pop', pan, 0.6))
        if 'tag' in e:
            ch.tags.append((t + float(e.get('tag_delay', 0.0)), e['tag']))
            ch.tags.sort(key=lambda v: v[0])
        for key, lst in (('alpha', ch.alpha), ('dim', ch.dim), ('aura', ch.aura), ('bleed', ch.bleed),
                         ('nose', ch.nose), ('eyes', ch.eyes)):
            if key in ('dim', 'aura') and e.get('do') in ('fail', 'quit', 'max'):
                continue                      # there it is a parameter of the action
            if key in e:
                lst.append((t, float(e[key]), float(e.get(key + '_dur', e.get('fade_dur', 0.6)))))
                lst.sort(key=lambda v: v[0])
        if 'plate' in e:
            ch.plates.append((t, bool(e['plate'])))
            ch.plates.sort(key=lambda v: v[0])

    def _add_drop(self, ch, t, delay, prm, roll):
        """Register the free path of a dropped plate so later actions keep it on the floor."""
        name = 'fail' if roll < 30 else 'quit'

        def hand_at_release():
            c = Ctx(ch, t + delay - 1e-3, t, prm)
            pose = ACTS[name](c)
            return plate_pos(pose)

        cache = {}

        def fn(tt, _t=t, _d=delay, _c=cache, _ch=ch, _r=roll):
            if 'p0' not in _c:
                _c['p0'] = hand_at_release()
                _c['kg'] = float(prm.get('kg', _ch.default_kg(_t)))
            return plate_drop_path(tt - (_t + _d), _c['p0'], plate_radius(_c['kg']), _ch.face_at(_t), roll=_r)

        ch.drops.append((t + delay, fn))
        ch.drops.sort(key=lambda d: d[0])
        self.cues.append((t + delay + 0.22, 'clank', clamp01((ch.x0 + 540) / 1080) * 2 - 1, 1.0))

    # ---- camera
    def _build_camera(self):
        self.cam_segs = []
        state = dict(x=0.0, zoom=1.0, y=0.0)
        for t, c in sorted(self.cams, key=lambda v: v[0]):
            start = self.cam_at_raw(t)
            target = dict(start)
            if 'focus' in c:
                ids = c['focus'] if isinstance(c['focus'], list) else [c['focus']]
                if ids == ['all']:
                    ids = [ch.id for ch in self.cast]
                xs = [self.by_id[i.lower()].x_at(t + float(c.get('dur', 0.8))) for i in ids]
                span = max(xs) - min(xs)
                target['x'] = (max(xs) + min(xs)) / 2.0 + float(c.get('offset', 0.0))
                target['zoom'] = float(c.get('zoom', max(0.8, min(2.0, 900.0 / (span + 360.0)))))
            for k in ('x', 'zoom', 'y'):
                if k in c:
                    target[k] = float(c[k])
            if c.get('sfx', True) and (abs(target['zoom'] - start['zoom']) > 0.25 or abs(target['x'] - start['x']) > 150):
                self.cues.append((t, 'whoosh', 0.0, 0.45))
            self.cam_segs.append((t, start, target, float(c.get('dur', 0.8)), EASES.get(c.get('ease', 'inout'))))
            state = target
        self._cam_final = state

    def cam_at_raw(self, t):
        st = dict(x=0.0, zoom=1.0, y=0.0)
        for (t0, s, tg, dur, ease) in self.cam_segs:
            if t < t0:
                break
            if dur <= 0 or t >= t0 + dur:
                st = dict(tg)
            else:
                k = ease((t - t0) / dur)
                st = {key: lerp(s[key], tg[key], k) for key in s}
        return st

    def cam_at(self, t):
        st = self.cam_at_raw(t)
        if self.raw.get('meta', {}).get('drift', True):
            st['x'] += math.sin(t * 0.37) * 6.0
            st['zoom'] *= 1.0 + math.sin(t * 0.23 + 1.0) * 0.006
        dx = dy = 0.0
        for (t0, amp) in self.shakes:
            u = t - t0
            if 0 <= u < 0.5:
                k = amp * (1 - u / 0.5) ** 2
                dx += wobble(t, 3.1) * k
                dy += wobble(t, 7.7) * k
        st['dx'], st['dy'] = dx, dy
        return st


# ---------------------------------------------------------------- renderer
class Renderer:
    def __init__(self, story, scale=1.0):
        self.s = story
        self.R = scale
        self.w, self.h = int(W * scale), int(H * scale)
        self.text = TextSprites()
        self.bg = self._background()
        self.sprite = self._glow_sprite(256)
        rng = np.random.default_rng(7)
        self.dither = (rng.random((self.h, self.w, 1), np.float32) - 0.5) * (1.6 / 255.0)
        self.vig = None
        vs = float(story.raw.get('meta', {}).get('vignette', 0.0))
        if vs > 0:                               # extra darkening toward the edges (moody scenes)
            yy, xx = np.mgrid[0:self.h, 0:self.w].astype(np.float32)
            r = np.hypot((xx / self.w - 0.5) / 0.62, (yy / self.h - 0.5) / 0.62)
            self.vig = (1.0 - vs * np.clip((r - 0.42) / 0.6, 0, 1) ** 1.5)[..., None].astype(np.float32)

    def _background(self):
        h, w = self.h, self.w
        yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
        nx = (xx / w - 0.5) * 2
        ny = (yy / h - 0.55) * 2
        vig = np.clip(1.0 - 0.42 * (nx ** 2 * 0.8 + ny ** 2 * 0.55), 0.35, 1.0)
        floor = FLOOR_Y * self.R
        band = np.exp(-((yy - floor) / (260.0 * self.R)) ** 2) * 0.012
        img = BG[None, None, :] * vig[..., None] + band[..., None] * np.array([0.8, 0.85, 1.0], np.float32)
        return img.astype(np.float32)

    @staticmethod
    def _glow_sprite(n):
        yy, xx = np.mgrid[0:n, 0:n].astype(np.float32)
        r = np.hypot(xx - n / 2 + 0.5, yy - n / 2 + 0.5) / (n / 2)
        return np.exp(-(r ** 2) / (2 * 0.33 ** 2)).astype(np.float32)

    # -- helpers
    def to_screen(self, p, cam):
        z = cam['zoom'] * self.R
        floor = FLOOR_Y * self.R + cam['y'] * z
        return ((p[0] - cam['x']) * z + self.w / 2 + cam['dx'] * self.R,
                floor - p[1] * z + cam['dy'] * self.R)

    def add_sprite(self, fb, cx, cy, rx, ry, color, strength):
        if strength <= 0.002 or rx < 2 or ry < 2:
            return
        x0, x1 = int(cx - rx), int(cx + rx)
        y0, y1 = int(cy - ry), int(cy + ry)
        if x1 <= 0 or y1 <= 0 or x0 >= self.w or y0 >= self.h:
            return
        spr = cv2.resize(self.sprite, (max(2, x1 - x0), max(2, y1 - y0)), interpolation=cv2.INTER_LINEAR)
        sx0, sy0 = max(0, -x0), max(0, -y0)
        X0, Y0 = max(0, x0), max(0, y0)
        X1, Y1 = min(self.w, x1), min(self.h, y1)
        sub = spr[sy0:sy0 + (Y1 - Y0), sx0:sx0 + (X1 - X0)]
        fb[Y0:Y1, X0:X1] += sub[..., None] * (color * strength)

    def put_text(self, fb, text, key, size, spacing, cx, cy, color, alpha=1.0, glow=0.0, scale=1.0):
        if alpha <= 0.003 or not text:
            return
        arr, ax, ay = self.text.get(text, key, size * self.R * scale, spacing)
        h, w = arr.shape
        x0 = int(round(cx - ax))
        y0 = int(round(cy - ay))
        X0, Y0 = max(0, x0), max(0, y0)
        X1, Y1 = min(self.w, x0 + w), min(self.h, y0 + h)
        if X1 <= X0 or Y1 <= Y0:
            return
        sub = arr[Y0 - y0:Y1 - y0, X0 - x0:X1 - x0]
        reg = fb[Y0:Y1, X0:X1]
        if glow > 0:
            sig = max(1.0, size * self.R * scale * 0.22)
            g = cv2.GaussianBlur(sub, (0, 0), sig)
            reg += g[..., None] * (color * glow * alpha)
        a = (sub * alpha)[..., None]
        reg *= 1 - a
        reg += a * color

    # -- figures
    def blood_items(self, ch, j, t, x_set):
        """Blood in world coords: lines (a, b, width x stroke, value), discs (p, radius, value) and
        floor pools (centre, rx, ry, value)."""
        lines, discs, pools = [], [], []
        b = ch.track(ch.bleed, t)
        if b > 0.01 and ch.set == 'pullup':
            w = 5.0 + 20.0 * min(1.0, b)
            for sgn in (-1.0, 1.0):                  # the bar where the hands grip (stays after letting go)
                gx = x_set + sgn * PU_GRIP
                lines.append((np.array([gx - w, PU_BAR_Y]), np.array([gx + w, PU_BAR_Y]), 0.55, min(1.0, b * 4.0)))
            for side in ('n', 'f'):                  # down the forearms, then the upper arms
                hand, el, sh = j['h' + side], j['e' + side], j['sh']
                qf = clamp01(b * 1.7)
                lines.append((hand, hand + (el - hand) * qf, 0.5, 1.0))
                qu = clamp01((b - 0.6) * 1.6) * 0.85
                if qu > 0:
                    lines.append((el, el + (sh - el) * qu, 0.45, 1.0))
                discs.append((hand, STROKE * 0.45, min(1.0, b * 3.0)))
        nose = ch.track(ch.nose, t)
        if nose > 0.01:                              # a nosebleed running down over the chin and chest
            d_ = j['neck'] - j['hip']
            d_ = d_ / max(1e-6, math.hypot(d_[0], d_[1]))
            n0 = j['head'] - d_ * 3.0
            chin = j['head'] - d_ * (HEAD_R - 2.0)
            lines.append((n0, n0 + (chin - n0) * clamp01(nose * 3.0), 0.3, 1.0))
            qt = clamp01(nose * 1.4 - 0.35)
            if qt > 0:
                lines.append((j['neck'], j['neck'] + (j['hip'] - j['neck']) * qt * 0.75, 0.42, 1.0))
        cnt, sx_ = {}, {}
        for d in ch.drips:
            if d['te'] > t:
                break
            if t < d['td']:                          # a drop swelling at the elbow or fingertips
                if d['form'] and d['src'] in j:
                    k = smooth((t - d['te']) / max(1e-3, d['td'] - d['te']))
                    off = 7.0 if d['src'][0] == 'e' else 6.0
                    discs.append((j[d['src']] - np.array([0.0, off]), 3.3 * d['size'] * k, 1.0))
                continue
            if t < d['tl']:                          # falling, with a short motion streak
                tau = t - d['td']
                tau0 = max(0.0, tau - 1.0 / 40.0)
                pa = d['p'] + np.array([d['v'][0] * tau0, d['v'][1] * tau0 - 0.5 * PU_G * tau0 * tau0])
                pb = d['p'] + np.array([d['v'][0] * tau, d['v'][1] * tau - 0.5 * PU_G * tau * tau])
                lines.append((pa, pb, 0.26 * d['size'], 1.0))
                discs.append((pb, 3.0 * d['size'], 1.0))
                continue
            xl = d['p'][0] + d['v'][0] * (d['tl'] - d['td'])
            us = (t - d['tl']) / 0.25
            if us < 1.0:                             # splat + two tiny droplets
                pools.append((np.array([xl, 0.0]), (3.0 + 8.0 * d['size']) * ease_out(min(1.0, us * 2.2)),
                              2.0 + 1.5 * d['size'], 1.0 - 0.4 * us))
                for k_ in (-1.0, 1.0):
                    discs.append((np.array([xl + k_ * 22.0 * us * d['size'], 2.0 + 34.0 * us * (1 - us) * d['size']]),
                                  1.8 * d['size'] * (1 - us), 1.0 - us))
            pools.append((np.array([xl, 0.0]), 4.0 + 4.0 * d['size'], 1.6 + 0.8 * d['size'], 0.75))
            if d['side'] in ('n', 'f'):
                cnt['all'] = cnt.get('all', 0) + 1
                sx_['all'] = sx_.get('all', 0.0) + xl
        n = cnt.get('all', 0)
        if n:                                        # one pool under him, growing with every drop
            rx = min(170.0, 12.0 + 8.5 * math.sqrt(n))
            cx = sx_['all'] / n
            pools.append((np.array([cx, 0.0]), rx, 2.6 + 0.085 * rx, 0.7))
            for k_, f_ in ((-0.5, 0.55), (0.42, 0.6)):   # uneven lobes
                pools.append((np.array([cx + k_ * rx, 0.0]), rx * f_, (2.6 + 0.085 * rx) * 0.85, 0.62))
        return lines, discs, pools

    def draw_figure(self, fb, ch, pose, cam, alpha, dim, boost):
        z = cam['zoom'] * self.R
        front = pose.j is not None
        j = dict(pose.j) if front else joints(pose)
        jitter = pose.shake
        if jitter:
            off = np.array([wobble(self.t, ch.index * 2.0) * jitter, wobble(self.t, ch.index * 5.0) * jitter * 0.5])
            j = {k: v + off for k, v in j.items()}
        S = {k: self.to_screen(v, cam) for k, v in j.items()}
        plate = None
        if pose.plate is not None:
            pp = plate_pos(pose) if pose.plate.get('mode') == 'hand' else pose.plate['pos']
            if pose.plate.get('mode') == 'hand' and jitter:
                pp = pp + np.array([wobble(self.t, ch.index * 2.0) * jitter, 0.0])
            plate = (self.to_screen(pp, cam), plate_radius(pose.plate['kg']) * z, pose.plate['kg'])
        pts = list(S.values())
        if plate:
            pts.append(plate[0])
        x_set = ch.x_at(self.t)
        set_lines = []
        if ch.set == 'desk':
            f_ = ch.face_at(self.t)
            for (pa, pb) in SET_LINES:
                set_lines.append((self.to_screen((x_set + pa[0] * f_, pa[1]), cam),
                                  self.to_screen((x_set + pb[0] * f_, pb[1]), cam)))
            for a_, b_ in set_lines:
                pts += [a_, b_]
        bar_line = None
        if ch.set == 'pullup' and ch.station:
            W_ = lambda q: self.to_screen((x_set + q[0], q[1]), cam)
            P_, B_, T_ = PU_POST, PU_BAR_Y, PU_BAR_Y + 34.0
            for sgn in (-1.0, 1.0):
                set_lines.append((W_((sgn * P_, 0.0)), W_((sgn * P_, T_))))                    # upright
                set_lines.append((W_((sgn * (P_ - 12.0), T_)), W_((sgn * (P_ + 12.0), T_))))    # cap
                set_lines.append((W_((sgn * P_, 62.0)), W_((sgn * (P_ + 44.0), 0.0))))         # feet
                set_lines.append((W_((sgn * P_, 62.0)), W_((sgn * (P_ - 44.0), 0.0))))
            bar_line = (W_((-P_ - 10.0, B_)), W_((P_ + 10.0, B_)))
            pts += [W_((-P_ - 50.0, 0.0)), W_((P_ + 50.0, T_))]
        blood = None
        if ch.set == 'pullup' or ch.drips:
            bl_lines, bl_discs, bl_pools = self.blood_items(ch, j, self.t, x_set)
            if bl_lines or bl_discs or bl_pools:
                blood = ([(self.to_screen(a_, cam), self.to_screen(b_, cam), wf, v) for a_, b_, wf, v in bl_lines],
                         [(self.to_screen(p_, cam), r_ * z, v) for p_, r_, v in bl_discs],
                         [(self.to_screen(c_, cam), rx * z, ry * z, v) for c_, rx, ry, v in bl_pools])
                for a_, b_, wf, v in blood[0]:
                    pts += [a_, b_]
                for p_, r_, v in blood[1]:
                    pts.append(p_)
                for c_, rx, ry, v in blood[2]:
                    pts += [(c_[0] - rx, c_[1] - ry), (c_[0] + rx, c_[1] + ry)]
        bag = None
        if ch.set == 'bag':
            f_ = ch.face_at(self.t)
            ang = math.radians(ch.bag_angle(self.t))
            d = np.array([math.sin(ang), -math.cos(ang)])          # down the chain
            pp = np.array([math.cos(ang), math.sin(ang)])           # across the bag
            pv = np.array([BAG_X, BAG_PIVOT_Y])
            top = pv + d * BAG_CHAIN
            bot = top + d * BAG_LEN
            outline = [top + pp * BAG_W, bot + pp * BAG_W]
            outline += [bot + (pp * math.cos(u) + d * math.sin(u)) * BAG_W for u in np.linspace(0, math.pi, 14)]
            outline += [top - pp * BAG_W]
            outline += [top + (-pp * math.cos(u) - d * math.sin(u)) * BAG_W for u in np.linspace(0, math.pi, 14)]
            W_ = lambda q: self.to_screen((x_set + q[0] * f_, q[1]), cam)
            chain = [(W_(pv + (top - pv) * k0), W_(pv + (top - pv) * k1), v)
                     for k0, k1, v in ((0.0, 0.34, 40), (0.34, 0.67, 90), (0.67, 1.0, 150))]
            bands = [(W_(top + d * BAG_LEN * k - pp * BAG_W), W_(top + d * BAG_LEN * k + pp * BAG_W)) for k in (0.22, 0.78)]
            bag = ([W_(q) for q in outline], chain, bands)
            pts += bag[0] + [W_(pv)]
        jar_coins = []
        if ch.set == 'jar':
            f_ = ch.face_at(self.t)
            W_ = lambda q: self.to_screen((x_set + q[0] * f_, q[1]), cam)
            for a_, b_ in zip(JAR[:-1], JAR[1:]):
                set_lines.append((W_(a_), W_(b_)))
            for a_, b_ in JAR_RIMS:
                set_lines.append((W_(a_), W_(b_)))
            v_ = ch.value_at(self.t)[0]
            fill = max(0.0, float(v_)) / ch.goal if isinstance(v_, (int, float)) and ch.goal else 0.0
            for i in range(int(min(13, round(13 * min(fill, 1.0))))):
                y_ = 16 + i * 10.4
                jx = ((i * 37) % 7) - 3
                jar_coins.append(('bar', W_((15 + jx, y_)), W_((81 + jx, y_))))
            if fill > 1.0:
                for k_ in range(min(7, int((fill - 1.0) * 4) + 1)):     # a mound above the rim
                    hw = max(8.0, 33.0 - 5.0 * k_)
                    y_ = 150 + 9.0 * (k_ + 1)
                    jar_coins.append(('bar', W_((48 - hw, y_)), W_((48 + hw, y_))))
                for q in JAR_SCATTER[:min(len(JAR_SCATTER), int((fill - 1.0) * 4))]:  # spilled coins
                    jar_coins.append(('ring', W_(q), None))
            for q in ((4, 8), (92, 184), (48, 220), (-24, 10), (120, 10)):
                pts.append(W_(q))
        for pr in pose.props:
            pts.append(self.to_screen(pr[1], cam))
        pad = (HEAD_R + 70.0) * z + (plate[1] if plate else 0)
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        x0 = int(min(xs) - pad)
        x1 = int(max(xs) + pad)
        y0 = int(min(ys) - pad)
        y1 = int(max(ys) + pad)
        floor = FLOOR_Y * self.R + cam['y'] * z + cam['dy'] * self.R
        if x1 < 0 or x0 > self.w or y0 > self.h:
            return
        ow, oh = x1 - x0, y1 - y0
        if ow < 8 or oh < 8:
            return
        far = np.zeros((oh, ow), np.uint8)
        near = np.zeros((oh, ow), np.uint8)
        core = np.zeros((oh, ow), np.uint8)
        setm = np.zeros((oh, ow), np.uint8) if set_lines else None
        th = max(2, int(round(STROKE * z)))
        cth = max(1, int(round(STROKE * z * 0.36)))
        SH = 16.0

        def P(p):
            return (int(round((p[0] - x0) * SH)), int(round((p[1] - y0) * SH)))

        def seg(img, a, b, t_, val=255):
            cv2.line(img, P(S[a]), P(S[b]), val, t_, cv2.LINE_AA, shift=4)

        same_legs = front or all(abs(pose.a[k + '_n'] - pose.a[k + '_f']) < 0.5 for k in ('th', 'sh'))
        same_arms = front or all(abs(pose.a[k + '_n'] - pose.a[k + '_f']) < 0.5 for k in ('ua', 'fa'))
        if not same_legs:
            for a_, b_ in (('hip', 'kf'), ('kf', 'af'), ('af', 'tf')):
                seg(far, a_, b_, th, 150)
        if not same_arms:
            for a_, b_ in (('sh', 'ef'), ('ef', 'hf')):
                seg(far, a_, b_, th, 150)
        segs = [('hip', 'kn'), ('kn', 'an'), ('an', 'tn'), ('hip', 'neck'), ('sh', 'en'), ('en', 'hn')]
        if front:
            segs += [('hip', 'kf'), ('kf', 'af'), ('af', 'tf'), ('sh', 'ef'), ('ef', 'hf')]
        for a_, b_ in segs:
            seg(near, a_, b_, th)
            seg(core, a_, b_, cth)
        if set_lines:
            st = max(2, int(round(STROKE * z * 0.55)))
            for a_, b_ in set_lines:
                cv2.line(setm, P(a_), P(b_), 255, st, cv2.LINE_AA, shift=4)
            if ch.set == 'desk' and not any(pr[0] in ('book', 'laptop') for pr in pose.props):
                f_ = ch.face_at(self.t)
                if ch.desk_prop == 'laptop':        # the laptop stays open on the desk
                    for pa, pb in LAPTOP_LINES:
                        cv2.line(setm, P(self.to_screen((x_set + pa[0] * f_, pa[1]), cam)),
                                 P(self.to_screen((x_set + pb[0] * f_, pb[1]), cam)), 255, st, cv2.LINE_AA, shift=4)
                else:                               # closed book on the desk
                    cb = [self.to_screen((x_set + bx * f_, by), cam) for bx, by in ((30, 145), (74, 145), (74, 153), (30, 153))]
                    cv2.polylines(setm, [np.array([P(q) for q in cb], np.int32)], True, 255, st, cv2.LINE_AA, shift=4)
        barm = None
        if bar_line:
            barm = np.zeros((oh, ow), np.uint8)
            cv2.line(barm, P(bar_line[0]), P(bar_line[1]), 255, max(2, int(round(STROKE * z * 0.55))), cv2.LINE_AA, shift=4)
        if bag:
            btk = max(2, int(round(STROKE * z * 0.5)))
            cv2.polylines(near, [np.array([P(q) for q in bag[0]], np.int32)], False, 170, btk, cv2.LINE_AA, shift=4)
            for a_, b_ in bag[2]:
                cv2.line(far, P(a_), P(b_), 110, max(1, btk // 2), cv2.LINE_AA, shift=4)
            for a_, b_, v in bag[1]:
                cv2.line(far, P(a_), P(b_), v, max(1, btk // 2), cv2.LINE_AA, shift=4)
        if jar_coins:
            ctk = max(2, int(round(STROKE * z * 0.3)))
            for kind, a_, b_ in jar_coins:
                if kind == 'bar':
                    cv2.line(near, P(a_), P(b_), 200, ctk, cv2.LINE_AA, shift=4)
                else:
                    cv2.circle(near, P(a_), int(round(9 * z * 16)), 200, max(1, ctk // 2), cv2.LINE_AA, shift=4)
        self.draw_props(near, core, pose, cam, z, P, th)
        hr = HEAD_R * z
        em = None
        if ch.eye_col is not None:                 # a ring head with glowing eyes
            rt = max(2, int(round(STROKE * z * 0.55)))
            cv2.circle(near, P(S['head']), int(round((hr - rt / 2.0) * SH)), 255, rt, cv2.LINE_AA, shift=4)
            cv2.circle(core, P(S['head']), int(round((hr - rt / 2.0) * SH)), 255, max(1, int(round(STROKE * z * 0.16))),
                       cv2.LINE_AA, shift=4)
            em = np.zeros((oh, ow), np.uint8)
            ey, st_ = pose.fx.get('ey', 0.0), pose.fx.get('strain', 0.0)
            hc = j['head']
            et = max(2, int(round(STROKE * z * 0.36 * (1 - 0.3 * st_))))
            for sgn in (-1.0, 1.0):                # angry slits: inner corners lower
                a_ = self.to_screen(hc + np.array([sgn * 4.0, ey - 2.0]), cam)
                b_ = self.to_screen(hc + np.array([sgn * 14.0, ey + 2.0]), cam)
                cv2.line(em, P(a_), P(b_), 255, et, cv2.LINE_AA, shift=4)
        else:
            cv2.circle(near, P(S['head']), int(round(hr * SH)), 255, -1, cv2.LINE_AA, shift=4)
            cv2.circle(core, P(S['head']), int(round(hr * 0.62 * SH)), 255, -1, cv2.LINE_AA, shift=4)
        bm = pm = None
        if blood:
            bm = np.zeros((oh, ow), np.uint8)
            pm = np.zeros((oh, ow), np.uint8) if blood[2] else None
            for a_, b_, wf, v in blood[0]:
                cv2.line(bm, P(a_), P(b_), int(255 * v), max(1, int(round(STROKE * z * wf))), cv2.LINE_AA, shift=4)
            for p_, r_, v in blood[1]:
                if r_ > 0.3:
                    cv2.circle(bm, P(p_), max(1, int(round(r_ * SH))), int(255 * v), -1, cv2.LINE_AA, shift=4)
            for c_, rx, ry, v in blood[2]:
                if rx > 0.5:
                    cv2.ellipse(pm, P(c_), (max(1, int(round(rx * SH))), max(1, int(round(ry * SH)))), 0, 0, 360,
                                int(255 * v), -1, cv2.LINE_AA, shift=4)
        if plate:
            (px, py), pr, kg = plate
            c = (int(round((px - x0) * SH)), int(round((py - y0) * SH)))
            rt = max(2, int(round(STROKE * z * 0.36)))
            cv2.circle(near, c, int(round(pr * SH)), 255, rt, cv2.LINE_AA, shift=4)
            cv2.circle(core, c, int(round(pr * SH)), 200, max(1, rt // 3), cv2.LINE_AA, shift=4)
            cv2.circle(far, c, int(round(pr * 0.64 * SH)), 120, max(1, rt // 2), cv2.LINE_AA, shift=4)
            if kg >= 150:
                cv2.circle(far, c, int(round(pr * 0.82 * SH)), 90, max(1, rt // 2), cv2.LINE_AA, shift=4)
            cv2.circle(near, c, int(round(pr * 0.2 * SH)), 255, -1, cv2.LINE_AA, shift=4)
            cv2.circle(core, c, int(round(pr * 0.13 * SH)), 255, -1, cv2.LINE_AA, shift=4)
        m = np.maximum(near, far).astype(np.float32) * (alpha / 255.0)
        if setm is not None:
            m = np.maximum(m, setm.astype(np.float32) * (max(alpha, ch.set_glow) * 0.5 / 255.0))
        if barm is not None:
            m = np.maximum(m, barm.astype(np.float32) * (max(alpha, ch.set_glow) * 0.78 / 255.0))
        cm = core.astype(np.float32) * (alpha / 255.0)
        # glow: tight (half res) + wide (quarter res)
        hw, hh = max(2, ow // 2), max(2, oh // 2)
        half = cv2.resize(m, (hw, hh), interpolation=cv2.INTER_AREA)
        gt = cv2.resize(cv2.GaussianBlur(half, (0, 0), max(0.8, 6.5 * z / 2)), (ow, oh), interpolation=cv2.INTER_LINEAR)
        qw, qh = max(2, ow // 4), max(2, oh // 4)
        quarter = cv2.resize(m, (qw, qh), interpolation=cv2.INTER_AREA)
        gw = cv2.resize(cv2.GaussianBlur(quarter, (0, 0), max(0.8, 24.0 * z / 4)), (ow, oh), interpolation=cv2.INTER_LINEAR)
        col = ch.color.copy()
        if dim > 0:
            grey = np.full(3, float(col.mean()), np.float32)
            col = col * (1 - 0.5 * dim) + grey * 0.5 * dim
        bright = (1.0 - 0.7 * dim)
        glow_k = boost * (1.0 - 0.55 * dim)
        inten = m * 0.92 + gt * 1.05 * glow_k + gw * 0.85 * glow_k
        rgb = inten[..., None] * (col * bright) + cm[..., None] * (np.float32(0.82) * bright * (1 - 0.6 * dim))
        if em is not None:                         # a dark face inside the ring, so the eyes stand out
            face = np.zeros((oh, ow), np.uint8)
            cv2.circle(face, P(S['head']), int(round(max(1.0, hr - rt * 0.85) * SH)), 255, -1, cv2.LINE_AA, shift=4)
            fm = cv2.GaussianBlur(face.astype(np.float32) / 255.0, (0, 0), max(0.6, 1.2 * z))
            rgb *= (1.0 - 0.82 * fm)[..., None]
        if bm is not None:                         # blood paints over the glow, then glows itself
            bmf = bm.astype(np.float32) * (max(alpha, 0.0) / 255.0)
            rgb *= (1.0 - 0.85 * np.clip(bmf * 1.3, 0.0, 1.0))[..., None]
            bq = cv2.resize(bmf, (hw, hh), interpolation=cv2.INTER_AREA)
            bg_ = cv2.resize(cv2.GaussianBlur(bq, (0, 0), max(0.8, 3.0 * z / 2)), (ow, oh), interpolation=cv2.INTER_LINEAR)
            rgb += (bmf * 0.95 + bg_ * 0.6)[..., None] * ch.blood_col
        if em is not None:
            lvl = ch.track(ch.eyes, self.t) * (1.0 + 0.5 * pose.fx.get('strain', 0.0))
            emf = em.astype(np.float32) * (lvl / 255.0)
            eq = cv2.resize(emf, (hw, hh), interpolation=cv2.INTER_AREA)
            eg = cv2.resize(cv2.GaussianBlur(eq, (0, 0), max(0.8, 5.0 * z / 2)), (ow, oh), interpolation=cv2.INTER_LINEAR)
            ew4 = cv2.resize(emf, (qw, qh), interpolation=cv2.INTER_AREA)
            ew = cv2.resize(cv2.GaussianBlur(ew4, (0, 0), max(0.8, 16.0 * z / 4)), (ow, oh), interpolation=cv2.INTER_LINEAR)
            rgb += (emf * 1.1 + eg * 1.4 + ew * 1.1)[..., None] * ch.eye_col
        # reflection below the floor
        fy = int(round(floor)) - y0
        if 0 < fy < oh + oh and self.s.raw.get('meta', {}).get('reflection', True):
            above = rgb[:max(0, min(fy, oh))]
            if above.shape[0] > 4:
                ref = above[::-1]
                rh = ref.shape[0]
                small = cv2.resize(ref, (max(2, ow // 2), max(2, rh // 2)), interpolation=cv2.INTER_AREA)
                small = cv2.GaussianBlur(small, (0, 0), max(0.6, 2.2 * z / 2))
                ref = cv2.resize(small, (ow, rh), interpolation=cv2.INTER_LINEAR)
                fade_len = 330.0 * z
                d = np.arange(rh, dtype=np.float32)
                fade = np.clip(1 - d / fade_len, 0, 1) ** 1.6 * 0.30
                ref = ref * fade[:, None, None]
                ry0 = y0 + fy
                Y0, Y1 = max(0, ry0), min(self.h, ry0 + rh)
                X0, X1 = max(0, x0), min(self.w, x1)
                if Y1 > Y0 and X1 > X0:
                    fb[Y0:Y1, X0:X1] += ref[Y0 - ry0:Y1 - ry0, X0 - x0:X1 - x0]
        if pm is not None:                         # the pool on the floor (not mirrored: it is on the mirror)
            pmf = pm.astype(np.float32) * (max(alpha, 0.0) / 255.0)
            pq = cv2.resize(pmf, (hw, hh), interpolation=cv2.INTER_AREA)
            pg = cv2.resize(cv2.GaussianBlur(pq, (0, 0), max(0.8, 4.0 * z / 2)), (ow, oh), interpolation=cv2.INTER_LINEAR)
            rgb += (pmf * 0.55 + pg * 0.35)[..., None] * ch.blood_col
        X0, Y0 = max(0, x0), max(0, y0)
        X1, Y1 = min(self.w, x1), min(self.h, y1)
        if X1 > X0 and Y1 > Y0:
            fb[Y0:Y1, X0:X1] += rgb[Y0 - y0:Y1 - y0, X0 - x0:X1 - x0]
        return S

    def draw_props(self, near, core, pose, cam, z, P, th):
        """Books and phones held or used by the figure (drawn in its color)."""
        pt = max(2, int(round(th * 0.6)))
        ct = max(1, int(round(th * 0.22)))
        for pr in pose.props:
            if pr[0] == 'book':
                _, spine, flip, f_ = pr
                L, ang = 30.0, 21.0
                ends = [spine + np.array([math.cos(math.radians(a_)) * L * f_, math.sin(math.radians(a_)) * L])
                        for a_ in (ang, 180 - ang)]
                if flip is not None:
                    a_ = lerp(ang, 180 - ang, flip)
                    ends.append(spine + np.array([math.cos(math.radians(a_)) * L * f_, math.sin(math.radians(a_)) * L]))
                s0 = P(self.to_screen(spine, cam))
                for e in ends:
                    e1 = P(self.to_screen(e, cam))
                    cv2.line(near, s0, e1, 255, pt, cv2.LINE_AA, shift=4)
                    cv2.line(core, s0, e1, 220, ct, cv2.LINE_AA, shift=4)
            elif pr[0] == 'laptop':
                _, ref, f_ = pr
                xc = ref[0] - 48.0 * f_
                for pa, pb in LAPTOP_LINES:
                    cv2.line(near, P(self.to_screen((xc + pa[0] * f_, pa[1]), cam)),
                             P(self.to_screen((xc + pb[0] * f_, pb[1]), cam)), 255, pt, cv2.LINE_AA, shift=4)
                cv2.line(core, P(self.to_screen((xc + 76 * f_, 151), cam)), P(self.to_screen((xc + 86 * f_, 191), cam)),
                         255, max(2, pt), cv2.LINE_AA, shift=4)      # glowing screen
            elif pr[0] == 'coin':
                c0 = P(self.to_screen(pr[1], cam))
                cv2.circle(near, c0, int(round(9 * z * 16)), 255, max(2, int(round(th * 0.4))), cv2.LINE_AA, shift=4)
                cv2.circle(core, c0, int(round(4 * z * 16)), 255, -1, cv2.LINE_AA, shift=4)
            elif pr[0] == 'phone':
                _, c0, f_ = pr
                ax = np.array([math.cos(math.radians(112)) * f_, math.sin(math.radians(112))])   # long axis, tilted to the face
                bx = np.array([ax[1] * f_, -ax[0] * f_]) * f_
                corners = [c0 + ax * 17 * sy + bx * 9 * sx for sx, sy in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
                poly = np.array([P(self.to_screen(q, cam)) for q in corners], np.int32)
                cv2.polylines(near, [poly], True, 255, pt, cv2.LINE_AA, shift=4)
                cv2.fillPoly(core, [poly], 255, cv2.LINE_AA, shift=4)

    # -- one frame
    def frame(self, t):
        self.t = t
        s = self.s
        cam = s.cam_at(t)
        z = cam['zoom'] * self.R
        fb = self.bg.copy()
        floor = FLOOR_Y * self.R + cam['y'] * z + cam['dy'] * self.R
        boost = 1.0
        for (tb, st) in s.pulses:
            u = t - tb
            if 0 <= u < 0.5:
                boost += st * math.exp(-u / 0.12)
        poses = []
        for ch in s.cast:
            alpha = ch.track(ch.alpha, t)
            if alpha <= 0.003 and not ch.plate_on(t) and not ch.set:
                poses.append(None)
                continue
            pose = ch.pose_at(t)
            dim = ch.track(ch.dim, t)
            aura = ch.track(ch.aura, t)
            poses.append((ch, pose, alpha, dim, aura))
        # auras + floor pools (behind everything)
        for item in poses:
            if not item:
                continue
            ch, pose, alpha, dim, aura = item
            cy_w = 170.0 if pose.j is None else float(pose.j['hip'][1] + pose.j['neck'][1]) / 2.0
            sx, sy = self.to_screen((ch.x_at(t), cy_w), cam)
            col = ch.aura_col
            self.add_sprite(fb, sx, sy, 340 * z, 380 * z, col, aura * alpha * (1 - 0.6 * dim) * boost)
            self.add_sprite(fb, sx, floor, 190 * z, 34 * z, col, (0.10 + aura * 0.6) * alpha * (1 - 0.6 * dim))
        # floor line
        fl = int(round(floor))
        if 0 <= fl < self.h - 2:
            xx = np.linspace(-1, 1, self.w, dtype=np.float32)
            line = (0.13 * np.clip(1.15 - xx ** 2, 0, 1))[:, None]
            th = max(1, int(round(2 * self.R)))
            fb[fl:fl + th] += line[None, :, :] * np.ones(3, np.float32)
        # figures (+ their reflections)
        screens = {}
        for item in poses:
            if not item:
                continue
            ch, pose, alpha, dim, aura = item
            if alpha <= 0.003 and ch.set:      # an empty desk stays behind, dimly
                self.draw_figure(fb, ch, pose, cam, 0.0, dim, boost)
                continue
            if alpha <= 0.003:
                if pose.plate is not None:   # a vanished character's plate stays on the floor
                    ghost = Pose(pose.a, pose.hip, pose.face, pose.plate)
                    self.draw_plate_only(fb, ch, ghost, cam, 0.45)
                continue
            screens[ch.id] = self.draw_figure(fb, ch, pose, cam, alpha, dim, boost)
        # labels
        for item in poses:
            if not item:
                continue
            ch, pose, alpha, dim, aura = item
            self.draw_labels(fb, ch, pose, cam, t, alpha, dim, floor)
        self.draw_titles(fb, t)
        # flashes
        for (tf, st, col) in s.flashes:
            u = t - tf
            if 0 <= u < 0.45:
                fb += col * (st * math.exp(-u / 0.12))
        if self.vig is not None:
            fb *= self.vig
        # fades
        k = 1.0
        if t < 0.35:
            k *= smooth(t / 0.35)
        end_fade = float(s.raw.get('meta', {}).get('fade_out', 0.6))
        if t > s.duration - end_fade:
            k *= 1 - smooth((t - (s.duration - end_fade)) / end_fade)
        if k < 1:
            fb *= k
        fb += self.dither
        np.clip(fb, 0, 1, out=fb)
        return (fb * 255.0 + 0.5).astype(np.uint8)

    def draw_plate_only(self, fb, ch, pose, cam, alpha):
        z = cam['zoom'] * self.R
        pp = pose.plate['pos']
        (px, py) = self.to_screen(pp, cam)
        pr = plate_radius(pose.plate['kg']) * z
        pad = int(pr + 50 * z)
        x0, y0 = int(px - pr - pad), int(py - pr - pad)
        ow = oh = int(2 * (pr + pad))
        if x0 > self.w or y0 > self.h or x0 + ow < 0 or ow < 4:
            return
        m = np.zeros((oh, ow), np.uint8)
        c = (int(round((px - x0) * 16)), int(round((py - y0) * 16)))
        cv2.circle(m, c, int(round(pr * 16)), 255, max(2, int(round(STROKE * z * 0.36))), cv2.LINE_AA, shift=4)
        cv2.circle(m, c, int(round(pr * 0.2 * 16)), 255, -1, cv2.LINE_AA, shift=4)
        mf = m.astype(np.float32) / 255.0
        g = cv2.GaussianBlur(mf, (0, 0), max(1.0, 6.0 * z))
        rgb = (mf * 0.9 + g * 0.9)[..., None] * ch.color * alpha
        X0, Y0 = max(0, x0), max(0, y0)
        X1, Y1 = min(self.w, x0 + ow), min(self.h, y0 + oh)
        if X1 > X0 and Y1 > Y0:
            fb[Y0:Y1, X0:X1] += rgb[Y0 - y0:Y1 - y0, X0 - x0:X1 - x0]

    def draw_labels(self, fb, ch, pose, cam, t, alpha, dim, floor):
        z = cam['zoom'] ** 0.55
        x = ch.x_at(t)
        sx, vy = self.to_screen((x, ch.value_y), cam)
        _, ny = self.to_screen((x, ch.name_y), cam)
        min_y = 405.0 * self.R                       # keep labels clear of the title block
        if vy < min_y:
            ny += min_y - vy
            vy = min_y
        fade = alpha * (1 - 0.45 * dim)
        jj = pose.j if pose.j is not None else joints(pose)
        top_w = max(float(jj['head'][1]) + HEAD_R, max(float(v[1]) for v in jj.values()))
        room = self.to_screen((x, top_w), cam)[1] - (ny + 16.0 * z * self.R)
        roomf = clamp01((room + 4.0 * self.R) / (26.0 * self.R))
        fade *= roomf
        # a speech line takes the name label's place while it is on screen
        speak, speech = 0.0, None
        for (ts, text, dur) in ch.says:
            u = t - ts
            if 0 <= u < dur:
                speak = min(1.0, u / 0.15) * (1 - smooth((u - (dur - 0.3)) / 0.3))
                speech = (text, u)
        if ch.show_label:
            v, tween, prev, cur = ch.value_at(t)
            txt = self.format_value(ch, v, prev, cur)
            pop = 1.0 + 0.16 * math.sin(math.pi * tween) if tween < 1 else 1.0
            if ch.battery:
                self.draw_battery(fb, sx, vy, z * pop, v, t, fade)
            elif txt:
                fit = self.value_fit(t, cam)
                self.put_text(fb, txt, 'bold', 50 * z * fit, 0.01, sx, vy, ch.color, fade,
                              glow=0.35 + 0.4 * (pop - 1) / 0.16, scale=pop)
            self.put_text(fb, ch.name.upper(), 'medium', 23 * z, 0.16, sx, ny, np.full(3, 0.82, np.float32),
                          fade * 0.95 * (1 - speak))
        if speech:
            text, u = speech
            k = out_back(u / 0.28)
            sfit = self.fit_scale(ch, t, cam, text, 'bolditalic', 34 * z, 0.0, 1.0)
            self.put_text(fb, text, 'bolditalic', 34 * z * sfit, 0.0, sx, ny + 4 * z * self.R, ch.color, speak * alpha * roomf,
                          glow=0.3, scale=0.6 + 0.4 * k)
        # status tag (under the floor); an empty tag clears the previous one with a short fade
        tag, before = None, None
        for (tt, text) in ch.tags:
            if t >= tt:
                before, tag = tag, (tt, text)
        tx, _ = self.to_screen((x, 0.0), cam)
        ty = floor + 60 * z * self.R
        if tag and tag[1]:
            a = smooth((t - tag[0]) / 0.35) * alpha
            self.put_text(fb, tag[1].upper(), 'semibold', 21 * z, 0.30, tx, ty, ch.color * 0.9, a * 0.85)
        elif tag and before and before[1] and t - tag[0] < 0.3:
            a = (1 - (t - tag[0]) / 0.3) * alpha
            self.put_text(fb, before[1].upper(), 'semibold', 21 * z, 0.30, tx, ty, ch.color * 0.9, a * 0.85)

    def draw_battery(self, fb, cx, cy, s, level, t, alpha):
        """A glowing battery icon with its charge, centred on (cx, cy): green, then yellow, then a blinking red."""
        try:
            lvl = max(0.0, min(100.0, float(level)))
        except (TypeError, ValueError):
            return
        col = hex_rgb('#46E07A') if lvl >= 50 else (hex_rgb('#FFD23F') if lvl >= 20 else hex_rgb('#FF4B4B'))
        if lvl < 15:
            alpha *= 0.3 + 0.7 * (1.0 if math.sin(t * 2 * math.pi * 2.2) > -0.25 else 0.0)
        if alpha <= 0.003:
            return
        R = self.R
        bw, bh, nub = 118 * s * R, 50 * s * R, 11 * s * R
        txt = '%d%%' % int(round(lvl))
        tw = self.text.width(txt, 'bold', 44 * s * R, 0.01)
        gap = 18 * s * R
        left = cx - (bw + nub + gap + tw) / 2.0
        top = cy - bh / 2.0
        pad = int(32 * s * R) + 2
        X0, Y0 = int(left) - pad, int(top) - pad
        X1, Y1 = int(left + bw + nub) + pad, int(top + bh) + pad
        w, h = X1 - X0, Y1 - Y0
        if w <= 2 or h <= 2:
            return
        m = np.zeros((h, w), np.uint8)
        SH = 16.0
        Q = lambda x, y: (int(round((x - X0) * SH)), int(round((y - Y0) * SH)))
        th = max(2, int(round(4.5 * s * R)))
        r = 9 * s * R                                   # rounded corners
        xa, xb, ya, yb = left, left + bw, top, top + bh
        for (p0, p1) in (((xa + r, ya), (xb - r, ya)), ((xa + r, yb), (xb - r, yb)),
                         ((xa, ya + r), (xa, yb - r)), ((xb, ya + r), (xb, yb - r))):
            cv2.line(m, Q(*p0), Q(*p1), 255, th, cv2.LINE_AA, shift=4)
        for (ccx, ccy, a0) in ((xa + r, ya + r, 180), (xb - r, ya + r, 270), (xb - r, yb - r, 0), (xa + r, yb - r, 90)):
            cv2.ellipse(m, Q(ccx, ccy), (int(round(r * SH)), int(round(r * SH))), 0, a0, a0 + 90, 255, th, cv2.LINE_AA, shift=4)
        cv2.rectangle(m, Q(xb + th * 0.3, cy - bh * 0.22), Q(xb + nub, cy + bh * 0.22), 255, -1, cv2.LINE_AA, shift=4)
        inset, bgap = th + 5 * s * R, 4.5 * s * R
        seg = (bw - 2 * inset - 4 * bgap) / 5.0
        for i in range(5):
            f = clamp01((lvl - 20.0 * i) / 20.0)
            if f <= 0:
                continue
            x0b = xa + inset + i * (seg + bgap)
            cv2.rectangle(m, Q(x0b, ya + inset), Q(x0b + seg * f, yb - inset), 255, -1, cv2.LINE_AA, shift=4)
        mf = m.astype(np.float32) / 255.0
        gl = cv2.GaussianBlur(mf, (0, 0), max(1.0, 7.0 * s * R))
        x0c, y0c, x1c, y1c = max(0, X0), max(0, Y0), min(self.w, X1), min(self.h, Y1)
        if x1c > x0c and y1c > y0c:
            sub = (mf * 0.95 + gl * 0.7)[y0c - Y0:y1c - Y0, x0c - X0:x1c - X0]
            fb[y0c:y1c, x0c:x1c] += sub[..., None] * (col * alpha)
        self.put_text(fb, txt, 'bold', 44 * s, 0.01, left + bw + nub + gap + tw / 2.0, cy, col, alpha, glow=0.35)

    def value_fit(self, t, cam):
        """One shared scale for every value label, so neighbours never touch (computed once per frame)."""
        key = (t, round(cam['zoom'], 5), tuple(round(o.x_at(t), 2) for o in self.s.cast))
        if getattr(self, '_vfit', (None,))[0] == key:
            return self._vfit[1]
        z = cam['zoom'] ** 0.55
        labs = []
        for o in self.s.cast:
            if not o.show_label or o.track(o.alpha, t) < 0.05:
                continue
            v, tween, prev, cur = o.value_at(t)
            ends = (prev, cur) if tween < 1 else (cur,)
            w = max(self.text.width(self.format_value(o, e, e, e), 'bold', 50 * z * self.R, 0.01) for e in ends)
            if w > 0:
                labs.append((o.x_at(t), w))
        labs.sort()
        fit = 1.0
        for (xa, wa), (xb, wb) in zip(labs, labs[1:]):
            room = 0.8 * abs(xb - xa) * cam['zoom'] * self.R
            fit = min(fit, room / ((wa + wb) / 2.0))
        fit = max(0.5, fit)
        self._vfit = (key, fit)
        return fit

    def fit_scale(self, ch, t, cam, text, key, size, spacing, share):
        """Shrink a label so it fits in the space between this character and its nearest neighbour."""
        others = [abs(o.x_at(t) - ch.x_at(t)) for o in self.s.cast if o is not ch]
        if not others:
            return 1.0
        room = share * min(others) * cam['zoom'] * self.R
        w = self.text.width(text, key, size * self.R, spacing)
        return max(0.55, min(1.0, room / w)) if w > 0 else 1.0

    @staticmethod
    def format_value(ch, v, prev, cur):
        if v is None or v == '':
            return ''
        if isinstance(v, str):
            return v
        dec = 0
        ends = (prev, cur) if v != cur else (cur,)    # decimals only while counting to/from one
        for x in ends:
            if isinstance(x, float) and not float(x).is_integer():
                dec = 1
        num = ('{:,.%df}' % dec).format(v) if abs(v) >= 1000 else ('{:.%df}' % dec).format(v)
        unit = (' ' + ch.unit) if ch.unit else ''
        return '%s%s%s' % (ch.prefix, num, unit)

    def draw_titles(self, fb, t):
        s = self.s
        R = self.R
        cx = self.w / 2
        end = s.end
        end_active = end is not None and t >= end[0]
        # main title: cross-fade between cards
        cur = None
        prev = None
        for i, item in enumerate(s.titles):
            if item[0] <= t:
                prev, cur = (s.titles[i - 1] if i > 0 else None), item
        if cur:
            u = t - cur[0]
            k = smooth(u / 0.45)
            if prev and u < 0.3:
                ko = 1 - smooth(u / 0.3)
                self._title(fb, prev, ko, -10 * (1 - ko), end_active)
            self._title(fb, cur, k * (1 - (smooth((t - end[0]) / 0.3) if end_active else 0)), 12 * (1 - k), end_active,
                        spacing=0.24 + 0.08 * (1 - k))
        # subtitle (e.g. DAY 12) with a number roll
        sub, sprev = None, None
        for i, (ts, text) in enumerate(s.subs):
            if ts <= t:
                sprev, sub = (s.subs[i - 1][1] if i > 0 else None), (ts, text)
        if sub:
            u = t - sub[0]
            text = self.roll_text(sprev, sub[1], clamp01(u / 0.5))
            a = 1.0 if sprev else smooth(u / 0.45)
            if end_active:
                a *= 1 - smooth((t - end[0]) / 0.3)
            self.put_text(fb, text.upper(), 'medium', 21, 0.38, cx, SUB_Y * R, np.full(3, 0.55, np.float32), a)
        if end_active:
            u = t - end[0]
            k = out_back(u / 0.5, 1.2)
            a = smooth(u / 0.35)
            col = end[2] if end[2] is not None else hex_rgb('#FFD23F')
            self.put_text(fb, end[1].upper(), 'bold', 56, 0.10, cx, TITLE_Y * R, col, a, glow=0.65, scale=0.85 + 0.15 * k)
            if end[3]:
                self.put_text(fb, end[3].upper(), 'medium', 21, 0.38, cx, SUB_Y * R, np.full(3, 0.6, np.float32), a)

    def _title(self, fb, item, a, dy, end_active, spacing=0.24):
        if a <= 0.003:
            return
        t0, text, tint, style = item
        col = tint * 0.55 + 0.45 * np.full(3, 0.92, np.float32) if tint is not None else np.full(3, 0.92, np.float32)
        if style == 'big':
            self.put_text(fb, text.upper(), 'bold', 54, 0.10, self.w / 2, (TITLE_Y + dy) * self.R, col, a, glow=0.4)
        else:
            self.put_text(fb, text.upper(), 'regular', 44, spacing, self.w / 2, (TITLE_Y + dy) * self.R, col, a, glow=0.18)

    @staticmethod
    def roll_text(prev, cur, k):
        if not prev or k >= 1:
            return cur
        rx = re.compile(r'(\d+(?:\.\d+)?)')
        mp, mc = rx.search(prev), rx.search(cur)
        if not mp or not mc or rx.sub('#', prev) != rx.sub('#', cur):
            return cur
        a, b = float(mp.group(1)), float(mc.group(1))
        v = lerp(a, b, ease_out(k))
        dec = 1 if '.' in mc.group(1) else 0
        return cur[:mc.start()] + ('{:.%df}' % dec).format(v) + cur[mc.end():]


# ---------------------------------------------------------------- output
_R = None


def _init_worker(path, scale):
    global _R
    _R = Renderer(Story(path), scale)


def _render_index(i):
    return _R.frame(i / _R.s.fps).tobytes()


def render_video(story_path, out_path, scale=1.0, workers=None, crf=18, audio=True):
    st = Story(story_path)
    n = int(round(st.duration * st.fps))
    w, h = int(W * scale), int(H * scale)
    tmp_video = out_path + '.video.mp4'
    cmd = ['ffmpeg', '-y', '-loglevel', 'error', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-s', '%dx%d' % (w, h),
           '-r', str(st.fps), '-i', '-', '-c:v', 'libx264', '-preset', 'veryfast', '-crf', str(crf),
           '-pix_fmt', 'yuv420p', '-movflags', '+faststart', tmp_video]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    workers = workers or max(1, min(4, (os.cpu_count() or 2)))
    import multiprocessing as mp
    ctx = mp.get_context('fork') if hasattr(os, 'fork') else mp.get_context()
    lum = []
    with ctx.Pool(workers, initializer=_init_worker, initargs=(story_path, scale)) as pool:
        for i, buf in enumerate(pool.imap(_render_index, range(n), chunksize=6)):
            proc.stdin.write(buf)
            if i % 3 == 0:
                arr = np.frombuffer(buf, np.uint8)[::97]
                lum.append(float(arr.mean()) / 255.0)
            if i % max(1, n // 20) == 0:
                print('  frame %d/%d' % (i, n), flush=True)
    proc.stdin.close()
    proc.wait()
    if proc.returncode:
        raise SystemExit('ffmpeg failed')
    jumps = np.abs(np.diff(lum)) if len(lum) > 1 else np.zeros(1)
    print('QA: max luminance change between sampled frames %.1f%% (keep flashes gentle)' % (100 * float(jumps.max())))
    if audio:
        import audio as au
        au.finish(st, tmp_video, out_path)
        os.remove(tmp_video)
    else:
        os.replace(tmp_video, out_path)
    print('wrote', out_path, '(%.1f s, %dx%d)' % (st.duration, w, h))


def render_stills(story_path, out_path, times, scale=0.5):
    r = Renderer(Story(story_path), scale)
    frames = [r.frame(t) for t in times]
    if len(frames) == 1 and not out_path.lower().endswith(('.jpg', '.jpeg')) and scale == 1.0:
        Image.fromarray(frames[0]).save(out_path)
        return
    th = 640
    tw = int(round(th * W / H))
    cols = min(len(frames), 6)
    rows = int(math.ceil(len(frames) / cols))
    sheet = Image.new('RGB', (cols * tw + (cols + 1) * 8, rows * (th + 30) + 8), (20, 20, 24))
    d = ImageDraw.Draw(sheet)
    for i, (t, f) in enumerate(zip(times, frames)):
        im = Image.fromarray(f).resize((tw, th), Image.LANCZOS)
        x = 8 + (i % cols) * (tw + 8)
        y = 8 + (i // cols) * (th + 30)
        sheet.paste(im, (x, y + 22))
        d.text((x + 4, y + 2), '%.2fs' % t, fill=(120, 255, 120), font=get_font('medium', 16))
    sheet.save(out_path, quality=90)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('story')
    ap.add_argument('out')
    ap.add_argument('--stills', help='comma-separated times for a contact sheet')
    ap.add_argument('--frame', type=float, help='render one full-size frame at this time')
    ap.add_argument('--draft', action='store_true', help='half resolution')
    ap.add_argument('--no-audio', action='store_true')
    ap.add_argument('--workers', type=int)
    ap.add_argument('--crf', type=int, default=18)
    a = ap.parse_args()
    if a.frame is not None:
        render_stills(a.story, a.out, [a.frame], scale=1.0)
    elif a.stills:
        render_stills(a.story, a.out, [float(x) for x in a.stills.split(',') if x.strip()])
    else:
        render_video(a.story, a.out, 0.5 if a.draft else 1.0, a.workers, a.crf, not a.no_audio)


if __name__ == '__main__':
    main()
