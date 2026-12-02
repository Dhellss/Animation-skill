# Neon Stickman Shorts: a Claude skill

Turn a one-line idea into a finished vertical short. Glowing neon stick figures, each one a mindset (Ego, Motivation, Discipline, Obsession...), compete day after day on a dark mirror floor, with counting labels, title cards and a "Which one are you?" ending. Claude writes the story and renders the animation and sound. You get an upload-ready 1080×1920 MP4 plus a YouTube title, description and hashtags.

![preview](docs/preview.jpg)

## What you get

- **Neon stick figures** with glow and mirror reflections, drawn entirely in code. There's no image generation and no paid tool.
- **Actions:** deadlift reps, heavy max pulls, failing, quitting, sitting, lying down, celebrating, flexing, walking and running. Desk scenes add studying or typing on a laptop, scrolling a phone, dozing off and cheering. Money scenes add coin jars that fill, drain and overflow. Fight scenes add punching bags: guard, jab-jab-cross combos, a power punch that sends the bag swinging, and gassing out. Grind scenes add a front-view pull-up bar with real rep mechanics (sticking points, failed reps, kicking legs), glowing-eyed characters, stylized blood that drips and pools, a battery meter that drains rep by rep, and a heartbeat.
- **Story devices:** counting stat labels (KG, KM, $, hours...), title cards with a DAY counter, speech lines, status tags ("QUIT", "BURNED OUT") and smooth camera moves.
- **Sound:** synthesized effects (plate clanks, thuds, risers, impacts) over your music or a dark drone, mixed to YouTube's -14 LUFS.
- **Beat sync:** give it your track and time every title, fail and flash to its bars and hits.
- **Gentle flashes:** every render reports its largest brightness jump so the video stays photosensitivity-friendly.

## Install

**Claude Code**

```bash
git clone https://github.com/Dhellss/Animation-skill ~/.claude/skills/neon-stickman-shorts
```

**Claude app (web or desktop)**

1. Download `neon-stickman-shorts.zip` from the Releases page. The ZIP must have the `neon-stickman-shorts/` folder at its top level, so GitHub's "Download ZIP" button won't work as it is.
2. In Claude, open **Customize → Skills** and upload the ZIP. Code execution must be turned on.

## Use it

Ask Claude things like:

- "Make a neon stickman short: who studies the most? Laziness, Motivation, Discipline, Obsession."
- "Give me 10 ideas for neon mindset shorts."
- "Here's my track (song.mp3). Sync the animation to the beat."
- "Gawa ka ng neon stick figure video tungkol sa pag-iipon ng pera."

## Run it yourself

```bash
pip install -r requirements.txt          # plus ffmpeg
python3 scripts/neon.py examples/who-gets-stronger.json out.mp4
python3 scripts/neon.py examples/who-gets-stronger.json sheet.jpg --stills 1,5,10,15,20,25
python3 scripts/beats.py song.mp3 beats.json
```

A 30-second short renders in about a minute on two CPU cores. Every story key and action is documented in [`references/story-format.md`](references/story-format.md), and [`examples/`](examples) has eight complete stories (lifting, running, studying, saving, creating, boxing and two pull-up grinds).

## Requirements

Python 3.9+ with numpy, opencv-python-headless, Pillow and scipy, plus ffmpeg.

## Credits

- Made by Dhellmar Mahilum ([TeckAnimation](https://github.com/Dhellss)) with Claude.
- The Inter typeface is by The Inter Project Authors, under the SIL Open Font License 1.1 (`assets/fonts/OFL.txt`).
- The visual style is inspired by neon stick-figure motivation shorts on YouTube. Make the stories your own.

## License

The code is under the MIT License (see `LICENSE`). The fonts in `assets/fonts` are under the SIL Open Font License 1.1.
