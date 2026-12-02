# Story format reference

A story is one JSON file with four parts: `meta`, `audio`, `cast` and `timeline`. Paths (music, beats) are relative to the story file. Start from `examples/` and change what you need.

## Contents
1. meta
2. audio
3. cast
4. timeline events and times
5. actions (what characters do)
6. camera
7. text: titles, labels, speech, tags, end card
8. sound effects
9. custom poses
10. layout and timing cheat sheet

## 1. meta

| key | default | meaning |
| --- | --- | --- |
| `title` | | Name of the video (for your notes) |
| `duration` | 30 | Length in seconds. Leave 2-2.5 s after the end card starts |
| `fps` | 30 | Frame rate |
| `drift` | true | Slow, subtle camera drift so wide shots never freeze |
| `reflection` | true | Mirror reflection under the floor |
| `fade_out` | 0.6 | Fade to black at the end (seconds) |
| `vignette` | 0 | Extra darkening toward the edges (0.4-0.6 for moody, single-character scenes) |

## 2. audio

| key | default | meaning |
| --- | --- | --- |
| `music` | none | The user's track (mp3/wav/m4a). Without it you get effects over a quiet drone |
| `music_start` | 0 | Seconds to skip at the start of the track |
| `beats` | none | `beats.json` from `beats.py`. Enables `bar`/`b`/`hit` times |
| `bpm`, `first_beat` | none | A beat grid without analysis (for example while waiting for the track) |
| `sfx` | true | Synthesized effects on or off |
| `bed` | `"drone"` | Background when there's no music: `"drone"` or `"none"` |
| `sfx_db` | -7 | Effects level relative to the music's loudness |
| `music_db`, `bed_db` | 0 | Extra gain in dB |
| `music_fade_out` | 1.2 | Music fade at the end (seconds) |
| `lufs` | -14 | Final loudness target (YouTube plays at -14) |

## 3. cast

One object per character, in left-to-right order.

```json
{"id": "ego", "name": "EGO", "color": "#FF5A5F", "value": 60, "unit": "KG", "do": "lift", "params": {"speed": 1.1}}
```

| key | default | meaning |
| --- | --- | --- |
| `id` | name, lowercased | Used by `who` and `focus` |
| `name` | id, uppercased | Shown under the number |
| `color` | trait palette | Hex color. Known names (EGO, MOTIVATION, DISCIPLINE, OBSESSION, TALENT, HYPE, CONSISTENCY, LAZINESS, EXCUSES, FEAR, PATIENCE, GREED) get their color automatically |
| `value` | "" | Starting stat: a number counts up when changed, a string is shown as it is |
| `unit` / `prefix` | "" | `"KG"`, `"KM"`, `"HRS"`, `"PAGES"`; prefix `"$"` gives `$1,200` |
| `do` + `params` | `idle` | The action at the start (see section 5) |
| `x` | auto | Position in px at zoom 1, 0 = center. Auto spacing is 265 px (narrower for 5+) |
| `face` | 1 | 1 = facing right, -1 = facing left |
| `plate` | true when the unit is KG/LB | Barbell plate (seen from the side). It grows with the weight |
| `set` | none | `"desk"` seats the character at a desk with a chair (study scenes). `"jar"` stands them next to a glass jar that fills with coins (savings scenes). `"bag"` puts them in a boxing stance in front of a hanging punching bag (fight and training scenes). `"pullup"` hangs them from a pull-up bar, seen from the front (single-character grind scenes). See section 5 |
| `goal` | 100000 | Jar only: the value that fills the jar. Past it, coins pile over the rim and spill on the floor |
| `prop` | `"book"` | Desk only: `"laptop"` puts an open laptop on the desk instead of a book (creators, coders, office work). `study` then types on it |
| `kg` | value | Plate size when the value isn't a weight |
| `aura` | 0.06 | Soft color haze behind the character |
| `alpha` | 1 | Start invisible with 0 and fade in later |
| `label` | true | false hides the number and name |
| `eyes` | none | A hex color gives the character a ring head with a dark face and glowing angry eyes (the dark OBSESSION look: white figure, `"eyes": "#FF2B2B"`) |
| `aura_color` | `color` | Color of the aura haze and floor glow, when it should differ from the figure |
| `blood` | `#D8101C` | Blood color for pull-up scenes (see `bleed`) |
| `battery` | false | The value is a charge (0-100) shown as a glowing battery with its % (green, then yellow, then a blinking red under 15%) instead of a number. Great for MOTIVATION draining away |
| `station` | true | Pull-up scenes: false skips drawing the bar and uprights, when two characters share one station at the same `x` |
| `set_glow` | 0.35 | How bright the set stays while the character is faded out. Give the station owner `1.0` so the bar stays lit while they are invisible |

## 4. timeline events and times

Every event has a `t` plus any mix of the keys below. Events at the same time are fine.

**Time (`t`) formats:**
- `12.5`: seconds.
- `"b17"`: beat 17.
- `"bar5"`: first beat of bar 5.
- `"bar5+2"`: bar 5 plus 2 beats.
- `"hit3"`: the 3rd strong hit from `beats.json`.

Beat and bar times need `audio.beats` or `audio.bpm`.

**Global keys:**
- `"title": "TEXT"`: new title card. Options: `"tint": "<id or hex>"` colors it softly, `"style": "big"` makes it bold and larger.
- `"sub": "DAY 30"`: the small line under the title. Numbers roll from the previous sub when the wording matches.
- `"cam": {...}`: camera move (section 6).
- `"flash": 0.15`: gentle full-screen flash (stay at or below 0.2). Options: `"flash_color": "#FFD23F"`, `"flash_sfx": "shutter"` (a camera flash) or `false` (silent).
- `"shake": 10`: camera shake in px, fading over 0.5 s.
- `"pulse": "beats"` (or `"bars"`, `"hits"`, or a list of times): glow throb. Options: `"pulse_until": "bar16"`, `"pulse_strength": 0.22`.
- `"sfx": "impact"` (or a list): an extra sound (section 8). Option: `"sfx_gain"`.
- `"end": "WHICH ONE ARE YOU?"`: end card (section 7). Options: `"tint"` (default gold), `"end_sub"`, `"end_sfx": false` (no riser and boom, when a big hit just played).
- `"heart": 92`: a heartbeat at that BPM until the next `heart` event; `0` stops it (silence before the big moment). Option: `"heart_gain"` (0.4-0.6).

**Character keys**, with `"who": "ego"`, `["ego", "hype"]` or `"all"`:
- `"do": "<action>"` plus that action's parameters as extra keys (section 5).
- `"set": 120`: new number, which counts up over 0.5 s. A big jump plays a plate "load" clank, a small one a tick. A string replaces the label text.
- `"say": "I'm done."`: speech in italic. It replaces the name label for `say_dur` seconds (default 1.6).
- `"tag": "QUIT"`: status under the floor. Option: `"tag_delay"`. A new action clears the old tag unless it sets one.
- `"alpha": 0`: fade out (vanish); `1` fades in. `"dim": 0.5` makes a character dull, `0` restores it. `"aura": 0.3` sets the haze strength. Durations come from `alpha_dur` / `dim_dur` / `aura_dur` or `fade_dur` (default 0.6).
- `"to": 300` with `"do": "walk"` or `"run"`: move to x = 300 (`speed` in px/s, default 150 walk and 330 run). `"x": 300` without an action jumps there, or slides with `"dur"`.
- `"face": -1`: turn around.
- `"plate": false`: remove the plate (`true` brings it back).
- `"bleed": 0.8`: pull-up scenes. Blood level, ramped over `bleed_dur`: 0.3 = bloody hands and bar, 0.8 = blood down the arms and steady drips from the elbows, 1.3 = heavy. Drops form at the elbows, fall, splat and grow one pool under the bar; after a `drop` they fall from the fingertips. Blood is stylized neon (no wounds).
- `"nose": 1`: a nosebleed running over the chin and down the chest (ramped over `nose_dur`).
- `"eyes": 1.9`: eye glow for characters with `eyes` (1 = normal), ramped over `eyes_dur`. It ignores `alpha`, so a figure at alpha 0 shows only its eyes in the dark.

When `do` is `fail`, `quit` or `max`, the `dim` and `aura` keys in that same event are parameters of the action, not instant changes.

## 5. actions

| action | parameters | what you see |
| --- | --- | --- |
| `idle` / `stand` | | Standing, breathing |
| `lift` | `kg`, `speed` (1.0), `effort` (0-1), `phase` | Deadlift reps with the plate. Effort slows the pull and adds a tremble. Characters are out of phase automatically |
| `hold` | `effort` | Standing at the top holding the bar |
| `max` | `kg`, `setup` (0.35), `dur` (1.8), `aura` (0.30) | One slow, heavy, successful pull, then a hold. At the top: impact sound, aura flare. Pair with a gentle `flash` |
| `fail` | `kg`, `attempt` (1.1), `dim` (0.55) | Strains at the bottom with a heavy tremble, the bar barely moves, then collapses to the floor sitting. The plate drops, thud and clank play, and the character dims. Add `"tag": "0 REPS"` (use `tag_delay` to time it) |
| `quit` | `release` (0.75), `dim` (0.45) | Stands up with the bar, lets it fall (it bounces and rolls), slumps. Pair with `say` and a `"tag": "QUIT"` |
| `sit` | `sad` (true) | Sitting on the floor, head down. The plate rests in front |
| `lie` | | Lying flat (asleep, resting, gave up). Getting up from it goes through a sit-up |
| `slump` | | Standing, head down, arms hanging (tired, unmotivated) |
| `celebrate` | | Arms up in a V with small hops |
| `flex` | | Double-biceps pose |
| `walk` | `to`, `speed`, `pace` | Walk cycle while moving to `to`. Idle when there is nowhere to go |
| `run` | `to`, `speed`, `pace` (1.0), `in_place` | Run cycle. `"in_place": true` keeps running in the spot (a treadmill race). `pace` sets the cadence (1.7 = sprint) |
| `pose` | `pose`, `angles`, `anchor`, `hip_y` | A held custom pose (section 9) |
| `study` | `speed` (1.0), `effort` (0-1), `page_every` (3.0) | Desk only. Writing in an open book, pages turning now and then; with `"prop": "laptop"`, typing with eyes on the screen. `speed` 3 with `effort` 1 is panicked cramming |
| `scroll` | | Desk only. Leaning back, glowing phone in hand, thumb flicking |
| `lounge` | | Desk only. Slumped back in the chair, head tipped back (bored, burned out) |
| `doze` | | Desk only. Asleep with the head on the desk. Pair with `"say": "Zzz..."` |
| `cheer` | | Desk only. Arms up, bouncing on the chair (passed, top of the class) |
| `save` | `every` (1.3) | Jar scenes. Drops a coin into the jar every `every` seconds, with a clink. The coin stack follows the character's value |
| `phone` | `show` | Standing with a phone: scrolling, or with `"show": true` holding a new one up proudly |
| `ready` | `hype` (0), `look` (0) | Pull-up scenes. Standing under the bar, front view. `hype` 1 bounces on the toes, `look` 1 hangs the head |
| `mount` | `look` (0.1) | Pull-up scenes. Dips, jumps, catches the bar and settles into a dead hang (about 0.8 s) |
| `hang` | `look` (0.4) | Pull-up scenes. Dead hang from the bar, breathing; `look` drops the head |
| `pullup` | `reps` (1), `up` (0.8), `hold` (0.1), `down` (0.8), `rest` (0.3), `lead` (0.12), `stick` (0), `tremble` (0), `kick` (0), `fail`, `fail_h` (0.52), `stall` (1.0), `finish` (`"hang"`), `look` (0.25), `count` (true) | Pull-up scenes, front view. Real rep mechanics: a slow start from the dead hang, elbows flaring as the chin clears the bar, a controlled lowering. `stick` 2-9 adds a grinding sticking point (8+ = a brutal last rep), `tremble` is a shake in px (1-4), `kick` (0-1) drives the knees up while grinding, `kip` (0-1) swings both knees up on every pull (fast, hyped reps). `fail: true` makes the last rep stall at `fail_h` and sink back. `finish: "top"` holds the chin over the bar. Each finished rep adds `count` to the value (1 by default; `-8` drains a battery, `0` counts nothing), with a breath, a strain on slow reps and a creaking bar on grinds. `tick_sfx` picks the count sound (`"clock"` for steady reps, `false` for none), `tick_gain` its level |
| `drop` | `from` (`"hang"` or `"top"`), `look` (0.8) | Pull-up scenes. Lets go of the bar, falls, absorbs the landing (a splash in the blood pool) and stands there gasping, head down |
| `guard` | | Boxing stance, fists up, bouncing lightly on the feet |
| `punch` | `speed` (1.0) | Jab, jab, cross on the bag, over and over. Every punch lands on the bag with a thud and makes it swing a little. `speed` 1.6+ is a fast, showy flurry |
| `power` | | One big wind-up punch that lands 0.5 s in: whoosh, impact, a hard bag swing, then back to guard. Pair with a gentle `flash` and a `shake` at +0.5 s |
| `winded` | `back` (30) | Bent over with hands on the knees, breathing hard (gassed out), a small step back from the bag |

Actions blend into each other over 0.25-0.75 s, so you only list the changes. Set `"blend": 0.5` on the event to override.

A plate dropped by `fail` or `quit` stays where it landed until that character lifts again. When a character vanishes (`alpha` 0), the plate stays on the floor dimly as a reminder.

Jar characters (`"set": "jar"`) stand to the left of their jar, and the coin stack shows `value / goal`. Use `"prefix": "₱"` (or `"$"`) for money; amounts get commas. `set` plays a coin, a ka-ching when the value crosses the goal, or a drain sound when it drops (a spending spree: `"set": 0`). Standing actions (idle, phone, slump, celebrate, flex) work next to the jar.

Bag characters (`"set": "bag"`) stand in a boxing stance with a punching bag hanging in front of them; its chain fades up into the dark. Punches are aimed at the bag's face so the fists always land on it, and each punch swings it a little (a `power` punch swings it hard). Punch thuds from characters outside the shot are quieter, so a close-up isn't drowned out. `sit` lands right under the bag (good for a knockdown, with `"sad": true`), and standing actions (idle, phone, slump, celebrate, flex) work in the stance spot. Avoid `lie` here: a lying body is wider than the space between two bags.

Pull-up characters (`"set": "pullup"`) are drawn from the front, hanging from a bar on two uprights. Use `hang`, `pullup` and `drop`; put the character at `"x": 0`. Good framing: `{"x": 0, "y": 80, "zoom": 1.75}` for a medium shot, `{"x": 0, "y": 220, "zoom": 2.2}` on the face, `{"x": 66, "y": 246, "zoom": 2.3}` on the hands and bar, `{"x": 0, "y": 215, "zoom": 2.6}` for eyes in the dark. The number shows above the bar, so a unit like `"/ 100"` reads as progress. See `examples/obsession-100-pullups.json`.

Desk characters (`"set": "desk"`) use the desk actions. When one vanishes, the empty desk and chair stay dimly behind. A closed book sits on the desk whenever the character isn't studying.

## 6. camera

```json
{"t": 4.0, "cam": {"focus": ["ego", "motivation"], "dur": 0.9}}
{"t": 9.0, "cam": {"focus": "ego", "zoom": 1.8}}
{"t": 13.0, "cam": {"x": 0, "zoom": 1.0, "dur": 1.0}}
```

| key | default | meaning |
| --- | --- | --- |
| `focus` | | Character id, list, or `["all"]`. The camera centers on them and zooms to fit (0.8-2.0) |
| `x`, `zoom` | | Explicit target. Zoom 1 shows the whole 4-character lineup |
| `y` | 0 | Raise (+) or lower (-) the view. Rarely needed |
| `offset` | 0 | Shift a focus target sideways (px) |
| `dur` | 0.8 | Move duration. Use 0 for a cut |
| `ease` | `inout` | `inout`, `out`, `in`, `linear`, `smooth` |
| `sfx` | true | A big move plays a soft whoosh |

The floor stays at the same height on screen. Labels grow less than the scene when you zoom in and shrink to fit the space between neighbours (long values like "10,000 SUBS" included). They are kept below the title block automatically. A focus on one character at zoom 1.8 works well for their big moment. With two characters, let `focus` pick the zoom.

## 7. text

- **Title:** Inter Regular, uppercase, widely spaced, centered near the top. The new card fades in while the old one fades out. Keep it to 26 characters if you can (32 at most).
- **Sub:** small spaced capitals under the title ("DAY 120", "MINUTE 14", "WEEK 3").
- **Number label:** bold, in the character's color, counting with a small pop. The name sits under it in small spaced capitals.
- **Speech:** bold italic in the character's color, popping in at the name label's place. 1-4 words.
- **Tag:** small spaced capitals under the floor in the character's color.
- **End card:** bold, letter-spaced, glowing (gold by default), replacing the title. Start it at least 2 s before `duration`.

## 8. sound effects

These play automatically:

| moment | sound |
| --- | --- |
| Title change | Swish + tick |
| `set` | Tick, or a plate "load" clank for a big jump. Jar characters: coin, ka-ching at the goal, drain when it drops |
| `save` | A coin clink each time a coin lands |
| `say` | Pop |
| `fail` | Strain, thud, clank |
| `quit` | Clank as the plate lands |
| `max` | Riser into an impact |
| `walk`/`run` start | Whoosh |
| Big camera move | Whoosh |
| `flash` | Hit (choose another with `"flash_sfx": "shutter"`, or `false` for none) |
| `punch` | A glove thud on the bag for every punch (quieter off screen) |
| `pullup` | A breath on every pull, a strain on slow reps, a creaking bar on grinds, a tick on each count |
| `drop` | A splash and a thud on landing |
| `bleed` | Soft drips as drops land in the pool |
| `heart` | Heartbeats |
| `power` | Whoosh into an impact |
| `end` | Riser into a boom with a shimmer |

Add more with `"sfx"`: `tick`, `title`, `pop`, `load`, `clank`, `thud`, `strain`, `riser`, `impact`, `boom`, `whoosh`, `hit`, `coin`, `kaching`, `drain`, `bell` (a notification ding for milestones; also a fine fight bell), `punch`, `shutter` (a camera click), `heartbeat`, `breath`, `creak`, `drip`, `splash`, `powerup` (a battery charging), `lowbatt` (two warning beeps), `powerdown` (a battery dying), `clock` (a dry tick). To check the sound alone, run `python3 scripts/audio.py story.json check.wav`.

## 9. custom poses

```json
{"t": 8, "who": "talent", "do": "pose", "pose": "stand", "angles": {"ua_n": 160, "fa_n": 175, "head": 20}}
```

Named poses: `stand`, `lift_top`, `lift_bottom`, `slump`, `sit`, `sit_sad`, `lie`, `celebrate`, `flex`.

Angle keys:
- `torso` and `head` (the head is relative to the torso).
- Arms: `ua_n`, `fa_n` (near upper arm and forearm), `ua_f`, `fa_f` (far side).
- Legs: `th_n`, `sh_n`, `th_f`, `sh_f` (thighs and shins), `ft_n`, `ft_f` (feet).

Angles are in degrees for a figure facing right: 0 points forward, 90 up, -90 down, 180 back.

The anchor is `"feet"` (default: the near foot stays planted) or `"hip"` with `hip_y` (height of the hip above the floor) for floor poses.

## 10. layout and timing cheat sheet

- **Frame:** 1080x1920, floor at y=1300, title at y=250, sub at y=318.
- **At zoom 1:** a standing figure is about 355 px tall, the number label sits about 450 px above the floor, and characters are 265 px apart.
- **Readable timing:** a title needs about 2 s on screen, a number change 0.5 s, a speech line 1.6 s, the end card at least 2 s.
- **Action timing:** `fail` needs `attempt` + about 1.5 s to settle, `max` takes `setup` + `dur`, `quit` about 1.3 s.
- **A 30 s story** is usually 9-11 beats: hook, show-off, first crack, a DAY jump, second crack, the grind, the test, the climax, the end card.
- **Stills:** about 25 ms each at half size. **Full render:** about 1 min per 30 s on 2 cores.
