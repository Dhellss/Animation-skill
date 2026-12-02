---
name: neon-stickman-shorts
description: Make vertical neon stick-figure "mindset battle" shorts for YouTube Shorts, TikTok and Reels. Glowing stick figures on a dark mirror floor each play a trait (Ego, Motivation, Discipline, Obsession...) and compete over days with counting weight or score labels, title cards, a DAY counter and a "Which one are you?" ending. Renders a finished 1080x1920 MP4 with sound, optionally synced to the user's music. Use this whenever the user wants a neon or glowing stickman animation, a mindset, discipline or motivation comparison short, a "who lifts / runs / studies / lasts the most" stick figure video, or an animation "in this neon style", even if they don't say neon.
---

# Neon stick-figure shorts

The finished video: a near-black stage with one thin floor line and a mirror reflection under it. Three to five glowing neon stick figures stand in a row, each one a trait with its own color, a big counting stat above it ("120 KG", "42.2 KM") and its name in small spaced capitals. A short uppercase title card at the top tells the story one line at a time, with a small "DAY 365" counter under it. The camera glides to whoever owns the moment. Characters strain, fail, quit, lie down, celebrate or pull a heavy lift while their aura flares. Italic speech lines ("I'm done.") pop in for a second. Status tags ("QUIT", "BURNED OUT") sit under the floor. The video ends on a gold "WHICH ONE ARE YOU?". There's no voiceover: it's text, motion and sound.

Everything is rendered by code in this folder. No image generation or paid tools are needed.

## The kit

| File | What it does |
| --- | --- |
| `scripts/neon.py` | Renders a story JSON to an MP4, a contact sheet of stills, or one frame |
| `scripts/audio.py` | Synthesized sound effects, the music mix and loudness (neon.py calls it) |
| `scripts/beats.py` | Finds the tempo, beats, bars and big hits of a music track |
| `references/story-format.md` | Every story key, action, pose, camera move and sound. Read it before writing a story |
| `examples/who-gets-stronger.json` | A complete lifting story timed in seconds |
| `examples/who-finishes-the-run.json` | A running story timed in bars (140 BPM) |
| `examples/who-passes-the-exam.json` | A study-desk story: studying, scrolling a phone, dozing off, cheering |
| `examples/who-saves-100k.json` | A savings story: coin jars that fill, drain and overflow, a phone flex |
| `examples/who-gets-1000-subs.json` | A creator story at laptops: quitting, fake subs that vanish, milestones with a bell |
| `examples/who-wins-the-fight.json` | A boxing story at punching bags: training, skipping, gassing out, a knockdown and a power-punch KO |
| `examples/motivation-runs-out.json` | A two-act grind: MOTIVATION's battery drains rep by rep until it dies and he fades away; DISCIPLINE takes the same bar and never stops |
| `examples/obsession-100-pullups.json` | A single-character grind: the dark OBSESSION (red eyes) doing 100 pull-ups through bleeding hands, a failed rep, a last rep and a drop into the blood pool |
| `assets/fonts/` | Inter (SIL Open Font License) |

### Setup

1. The kit is the folder that holds this SKILL.md (find it with `find / -name SKILL.md -path "*neon-stickman-shorts*" 2>/dev/null`). If `scripts/neon.py` is not next to it (the skill was saved without its files), get the full kit: `git clone --depth 1 https://github.com/Dhellss/Animation-skill /tmp/neon-stickman-shorts` and use that folder. If that fails too, ask the user for the GitHub link of their copy.
2. Requirements: Python 3 with numpy, opencv-python-headless, Pillow and scipy, plus ffmpeg. Check with `python3 -c "import numpy, cv2, PIL, scipy"` and `ffmpeg -version`. Install what's missing with `pip install -r requirements.txt` (add `--break-system-packages` if pip refuses).
3. Work in a project folder such as `~/shorts/<slug>/` with the story JSON and any music next to it. Treat the kit as read-only: copy an example, don't edit it in place.

## Workflow

Keep the user informed with a short task list. Steps 5-7 are quick, so iterate freely.

### 1. Intake (ask once)

Skip anything the user already said. Use AskUserQuestion if available, otherwise one plain message:

- **Story:** their idea, or "give me 10 ideas".
- **Sound:** their own music track (they upload it) or sound effects only. With no music, the video gets synthesized effects over a quiet dark drone, and they can still add a trending sound in the YouTube app.
- **Length:** default 30 s; 20-45 s works.
- **On-screen language:** default English (keep it short in any language).

### 2. Ideas (when asked)

Give exactly 10 original concepts, numbered, and ask for a number back. Each idea gets:

- **Title** (curiosity-driven, e.g. "Who Finishes the Run?").
- **Cast**: 3-5 traits with colors.
- **The stat**: what is measured (KG lifted, KM run, hours studied, $ saved, pages read).
- **The arc** in one line, and **the twist** (who wins and why).
- **The final question** on the end card.

Vary the activities across the 10 (lifting, running, studying at a desk, saving money, creating at a laptop, boxing at a punching bag, a one-character grind such as pull-ups at a bar, walking a long road, a mix) and the casts (Ego, Talent, Hype, Motivation, Excuses, Laziness, Fear, Discipline, Consistency, Patience, Obsession).

### 3. Beat sheet

Plan 8-11 beats of about 2.5-3.5 s before writing any JSON. The formula that makes this format work:

1. **Hook (0-2.5 s):** the question as the first title, everyone equal ("WHO GETS STRONGER?", DAY 1, same number).
2. **The flashy start:** the showy trait (Ego, Talent, Hype) jumps ahead with a big number and a cocky line ("Easy.").
3. **Cracks:** someone fails, quits, sits or lies down. Close up on them, add a status tag ("QUIT", "0 REPS", "BURNED OUT").
4. **The grind:** steady traits climb in small steps while the DAY counter jumps (7, 21, 60, 120, 300, 365).
5. **The test:** the weight or distance that broke someone comes back, and the steady trait handles it calmly.
6. **The climax:** the obsessive trait goes past everyone (a `max` lift or a faster run, aura flare, a gentle flash).
7. **The end card** (last 2-2.5 s): "WHICH ONE ARE YOU?" (or a variant) in gold on a wide shot.

For a **one-character grind** (inspirational clips like `obsession-100-pullups.json`) the arc is different: eyes in the dark → a few easy reps → time skips on the counter while the cost shows (blood, trembling, slower reps) → the body fails once → he goes again ("One more.") → the last rep in slow motion with the heartbeat cut to silence → the payoff hit → he lets go → a question end card ("HOW BAD DO YOU WANT IT?"). Use `"vignette": 0.55` and tight camera work (eyes, hands, face).

Write every title as one short uppercase sentence, ideally 26 characters or fewer, never more than 32 (longer runs off the sides). The story should be readable from the titles alone.

### 4. Music sync (only with a track)

Run `python3 <kit>/scripts/beats.py music.mp3 beats.json`. It prints the tempo, bar start times, strong hits and silences.

- Put each title change on a bar (`"t": "bar3"`).
- Put fails, impacts and flashes on strong hits (`"t": "hit7"`).
- Put the end card on the last big hit or bar.
- Use `music_start` to skip a long intro, and set `meta.duration` to end on a phrase.
- `"pulse": "beats"` makes the figures throb on the beat during the climax.

When there's a known BPM but no file yet, `"audio": {"bpm": 140}` gives the same bar and beat times.

### 5. Write `story.json`

Read `references/story-format.md`, then start from the example closest to the idea. The story is a cast plus a list of timed events. Each event can change a title, the camera, or one or more characters (an action, a new value, a speech line, a status tag, a fade).

### 6. Look check (stills)

```
python3 <kit>/scripts/neon.py story.json sheet.jpg --stills 1.2,3.6,6.5,9.4,12,14.5,17,20,23,26,29
```

Pick one time per beat, about 0.5 s after its key action. Look at the sheet, fix what's wrong, and render it again. Common fixes:

- A title running off the sides: shorten it.
- A focus shot that frames the wrong person: change `focus` or `zoom`.
- A character off-screen when they matter.
- Speech longer than about 4 words.
- A label still counting when the beat changes.

If the user is around, send them the sheet with a one-line beat summary. Otherwise go on.

### 7. Render

```
python3 <kit>/scripts/neon.py story.json out/<slug>.mp4
```

This takes about 1 minute per 30 s on 2 CPU cores (`--draft` renders half size for a quick look). The script prints a QA line with the largest frame-to-frame brightness jump. Keep it under about 15% outside one deliberate hit: viewers with photosensitivity matter, and gentle flashes look better anyway. The audio comes out at about -14 LUFS.

### 8. Deliver

Send the MP4 (SendUserFile when available) with two or three lines on what happens. Then always add the YouTube upload text:

```
Title: <curiosity title> <one emoji> #shorts

Description:
<hook line>
<one line per character's fate, each starting with an emoji in its color>

💬 <the end-card question, asking for comments>
🔔 Subscribe for more stick man animations!

#shorts #stickman #animation #<12-15 relevant tags>
```

Offer one next step: tweaks, a version synced to their music, or the next idea from the list.

## Style rules

- **Colors carry identity.** Defaults: EGO red `#FF5A5F`, MOTIVATION blue `#5EC8FF`, DISCIPLINE white `#F4F4F4`, OBSESSION gold `#FFD23F`, TALENT teal `#3EE6C1`, HYPE orange `#FF9F43`, CONSISTENCY violet `#9B7BFF`, EXCUSES and LAZINESS grey `#9A9A9A`. Keep each trait's color the same across a channel's videos.
- **Numbers do the talking.** The stat counts up on every change. Show progress in steps, not one jump, except for the show-off.
- **The camera follows the beat.** Use a wide shot for comparisons, `focus` on one or two characters for their moment, then wide again. Keep zoom between 1.0 and 2.0.
- **Something always moves.** Lifters keep repping at their own rhythm, runners keep running, and idle figures breathe. Defeated characters dim (fail and quit do this on their own). A vanished character's dropped plate stays on the floor as a reminder.
- **Short text.** Titles are one sentence. Speech is 1-4 words, in character ("Watch this.", "Tomorrow.", "I'm done."). Tags are 1-3 words.
- **Gentle light.** Flashes stay at or below 0.2, with at most one per beat.
- **Shorts UI.** YouTube's buttons cover the right edge and its caption covers the bottom fifth of the screen. Titles at the top are always safe. Keep speech and the key action away from the far right, and put nothing important below the tags.

## Rules

- **Original stories only.** Use the style freely, but never recreate another creator's video beat for beat or reuse their title lines. Offer an original take on the same idea instead.
- **No real people** as characters, and no brands or logos.
- **Music** is only a track the user supplies and is allowed to use (their own, or royalty-free such as the YouTube Audio Library). Otherwise use sound effects only.
- **Text must read correctly.** Check the stills before the full render.

## Going further

- **New activity** (push-ups, a book, a phone): add an `act_<name>` function in `neon.py` that returns a `Pose`, following `act_lift` or `act_celebrate`, register it in `ACTS`, and render a test frame with `--frame`. Small props can be drawn in `draw_figure` next to the plate.
- **Custom one-off poses** need no code: use `"do": "pose"` with joint angles (see the reference).
- **Fonts:** Inter is bundled. The renderer falls back to a system Inter, then DejaVu Sans.
