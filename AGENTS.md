# koma-rig Agent Conventions

`koma-rig` is a reusable AI video workstation. Keep tracked repository paths for shared tooling, docs, and skills; isolate every actual production inside `projects/<slug>/` (gitignored).

## Production Workspace Layout

Create one directory per production at `projects/<slug>/` using lowercase `kebab-case` (e.g., `projects/koma-launch/`):

```text
projects/<slug>/
├── brief.md          # Goal, audience, duration, aspect ratio, constraints
├── storyboard.md     # Director treatment, shot table, pacing, retention check
├── manifest.json     # Declarative shot list, frames, prompts, VO, captions, titles
├── prompts/          # Compiled prompts (image.md, video.md, per-shot specs)
├── assets/           # Character sheets, keyframes, style refs, cleared audio
│   ├── audio/        # Cleared music/foley, VO files (vo_<id>.mp3), library.json
│   └── credits.md    # Source URLs, licenses, media IDs, edit notes
├── scene/            # Editable Track 3B code-motion source & custom build scripts
├── dailies/          # Track 3A raw generated clips and early proxies
├── work/             # Disposable review guides, flow_state.json, contact sheets
└── renders/          # Candidate cuts and verified master exports (master.mp4)
```

Keep private reference clips, comparison copies, and unverified takes in `work/` so `renders/` stays clean for delivery.

## Track 3A Default Pipeline (Keyframe-Locked I2V)

- Lock protagonist identity and film palette first by generating `assets/kf_01.png` (Nano Banana) and using it as the character reference for subsequent keyframes (`kf_02.png`…); reserve pure `t2v` for non-character or wide establishing shots.
- Drive batch generation from `projects/<slug>/manifest.json` via `uv run python scripts/render_dailies.py projects/<slug>` (sequential execution required for `gflow`'s single-profile lock; auto-skips valid existing dailies; supports `--only`, `--force`, `--dry-run`, and `--voiceover-only`).
- `gflow` operational constraints: set `GFLOW_CLI_AGENT_CENTRIC_COMPOSER=1` on migrated Flow accounts; never run `gflow auth accept-upload-terms` on the user's behalf—the account owner accepts upload terms once inside `gflow auth open --url https://flow.google.com`.
- Assemble and verify masters via `uv run python scripts/assemble.py projects/<slug>` (auto-calibrates per-shot EBU R128 loudness, renders Skia chapter cards/subtitles, mixes optional VO with ambient ducking, encodes strict Rec.709 H.264, and runs `cinetic-studio/scripts/review.py --web --max-peak -1.0`).

## Skill Routing & Handoff

Reach each skill by task branch and pass artifacts through the project folder above:

- **Storyboarding, dramaturgy, camera/lighting direction, retention audit, video prompts** → `.agents/skills/video/SKILL.md` (writes `storyboard.md`, `prompts/video.md`).
- **Character sheets, keyframes, multi-panel boards, style extraction** → `.agents/skills/image/SKILL.md` (writes `prompts/image.md`, outputs to `assets/`).
- **Code-driven motion graphics, kinetic typography, audio scoring, pacing/master verification** → `.agents/skills/cinetic-studio/SKILL.md` (reads `storyboard.md` and `assets/`, builds in `scene/`, inspects in `work/`, exports to `renders/`).

## Runtime & Repo Hygiene

- Execute Python and skill helper scripts with `uv run python ...` from the repo root so the pinned workstation environment (`numpy`, `cv2`, `skia`, `uharfbuzz`) is used consistently.
- Treat `.agents/skills/` as upstream-managed via `skills-lock.json`; place custom scripts and packages outside `.agents/skills/`.
- Keep secrets in `.env` (gitignored) and commit only sanitized templates (`.env.example`) when adding remote provider integrations.
