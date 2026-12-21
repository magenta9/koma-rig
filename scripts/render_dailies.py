"""Manifest-driven Track 3A dailies & optional voiceover renderer for koma-rig.

Usage:
  uv run python scripts/render_dailies.py projects/<slug> [--dry-run]
  uv run python scripts/render_dailies.py projects/<slug> --only 01,03 --force
  uv run python scripts/render_dailies.py projects/<slug> --voiceover-only
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from datetime import date
from pathlib import Path
from typing import Any


def probe_valid_media(path: Path) -> bool:
    if not path.exists() or path.stat().st_size < 1024:
        return False
    res = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=nw=1:nk=1",
            str(path),
        ],
        capture_output=True,
        text=True,
    )
    if res.returncode != 0:
        return False
    try:
        return float(res.stdout.strip()) > 0.5
    except ValueError:
        return False


def load_state(state_path: Path) -> dict[str, Any]:
    if state_path.exists():
        return json.loads(state_path.read_text(encoding="utf-8"))
    return {"project_id": None, "shots": {}}


def save_state(state_path: Path, state: dict[str, Any]) -> None:
    state_path.parent.mkdir(parents=True, exist_ok=True)
    state_path.write_text(json.dumps(state, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def build_env() -> dict[str, str]:
    env = os.environ.copy()
    env.setdefault("GFLOW_CLI_AGENT_CENTRIC_COMPOSER", "1")
    return env


def ensure_flow_project(manifest: dict[str, Any], state: dict[str, Any], env: dict[str, str]) -> str | None:
    if state.get("project_id"):
        return state["project_id"]
    if manifest.get("flow_project_id"):
        state["project_id"] = manifest["flow_project_id"]
        return state["project_id"]
    return None


def parse_json_output(stdout: str) -> dict[str, Any]:
    text = stdout.strip()
    start = text.find("{")
    if start == -1:
        return {}
    try:
        return json.loads(text[start:])
    except json.JSONDecodeError:
        return {}


def resolve_latest_flow_project(env: dict[str, str]) -> str | None:
    res = subprocess.run(["gflow", "project", "list", "--json"], env=env, capture_output=True, text=True)
    if res.returncode != 0:
        return None
    data = parse_json_output(res.stdout)
    projects = data.get("projects") or []
    if projects:
        return projects[0].get("project_id")
    return None


def render_shot_flow(
    project_dir: Path,
    manifest: dict[str, Any],
    shot: dict[str, Any],
    state: dict[str, Any],
    env: dict[str, str],
    max_credits: int | None,
    dry_run: bool,
) -> dict[str, Any]:
    mode = shot.get("mode", "i2v")
    model = shot.get("model") or manifest.get("model", "omni-1.2-flash")
    aspect = shot.get("aspect") or manifest.get("aspect", "16:9")
    duration = int(shot.get("duration") or manifest.get("duration", 8))
    out_path = project_dir / shot["out"]
    out_path.parent.mkdir(parents=True, exist_ok=True)

    cmd = ["gflow", "video", mode]
    if mode == "i2v":
        frame_rel = shot.get("initial_frame")
        if not frame_rel:
            raise ValueError(f"Shot {shot['id']} has mode=i2v but no initial_frame")
        frame_path = project_dir / frame_rel
        if not frame_path.exists():
            raise FileNotFoundError(f"Missing initial frame for shot {shot['id']}: {frame_path}")
        cmd.extend(["--initial-frame", str(frame_path)])
        if shot.get("end_frame"):
            end_path = project_dir / shot["end_frame"]
            if not end_path.exists():
                raise FileNotFoundError(f"Missing end frame for shot {shot['id']}: {end_path}")
            cmd.extend(["--end-frame", str(end_path)])

    cmd.extend(["--aspect", aspect, "--model", model, "--duration", str(duration)])
    if max_credits is not None:
        cmd.extend(["--max-credits", str(max_credits)])
    else:
        cmd.append("--no-max-credits")

    project_id = ensure_flow_project(manifest, state, env)
    if project_id:
        cmd.extend(["--project", project_id])
    elif manifest.get("project_title"):
        cmd.extend(["--project-title", manifest["project_title"]])

    cmd.extend(["--out-file", str(out_path), "--json", shot["prompt"]])

    if dry_run:
        print(f"[dry-run] Shot {shot['id']} ({mode}, {model}, {duration}s) -> {out_path}")
        return {"dry_run": True}

    print(f"=== Rendering Shot {shot['id']} ({mode}, {model}, {duration}s) -> {out_path} ===", flush=True)
    proc = subprocess.run(cmd, env=env, capture_output=True, text=True)
    payload = parse_json_output(proc.stdout)
    if proc.returncode != 0:
        print(proc.stdout.strip(), flush=True)
        print(proc.stderr.strip(), file=sys.stderr, flush=True)
        raise RuntimeError(f"Shot {shot['id']} failed with exit code {proc.returncode}")

    if not state.get("project_id"):
        state["project_id"] = resolve_latest_flow_project(env)

    entry = {
        "mode": mode,
        "model": model,
        "duration": duration,
        "out": shot["out"],
        "initial_frame": shot.get("initial_frame"),
        "media_id": payload.get("media_id"),
        "status": payload.get("generation_status"),
    }
    state.setdefault("shots", {})[shot["id"]] = entry
    print(f"Shot {shot['id']} OK (media_id={entry['media_id']})", flush=True)
    return entry


def render_voiceover(
    project_dir: Path,
    manifest: dict[str, Any],
    shots: list[dict[str, Any]],
    env: dict[str, str],
    force: bool,
    dry_run: bool,
) -> None:
    vo_cfg = manifest.get("voiceover") or {}
    if not vo_cfg.get("enabled"):
        return

    provider = vo_cfg.get("provider", "edge")
    voice = vo_cfg.get("voice", "zh-CN-YunjianNeural")
    rate = vo_cfg.get("rate", "-4%")
    pitch = vo_cfg.get("pitch", "-1Hz")
    audio_dir = project_dir / "assets" / "audio"
    audio_dir.mkdir(parents=True, exist_ok=True)

    for shot in shots:
        text = (shot.get("narration") or "").strip()
        if not text:
            continue
        out_audio = project_dir / (shot.get("voiceover_file") or f"assets/audio/vo_{shot['id']}.mp3")
        if not force and probe_valid_media(out_audio):
            print(f"[skip] VO {shot['id']} exists: {out_audio}", flush=True)
            continue
        if dry_run:
            print(f"[dry-run] VO {shot['id']} ({provider}/{voice}) -> {out_audio}", flush=True)
            continue
        if out_audio.exists():
            out_audio.unlink()
        cmd = [
            "gflow",
            "voice",
            "tts",
            text,
            "--provider",
            provider,
            "--voice",
            voice,
            "--out-file",
            str(out_audio),
            "--json",
        ]
        if provider == "edge":
            cmd.extend(["--rate", rate, "--pitch", pitch])
        print(f"=== Synthesizing VO {shot['id']} -> {out_audio} ===", flush=True)
        proc = subprocess.run(cmd, env=env, capture_output=True, text=True)
        if proc.returncode != 0:
            print(proc.stdout.strip(), flush=True)
            print(proc.stderr.strip(), file=sys.stderr, flush=True)
            raise RuntimeError(f"VO {shot['id']} failed with exit code {proc.returncode}")
        print(f"VO {shot['id']} OK", flush=True)


def write_credits(project_dir: Path, manifest: dict[str, Any], state: dict[str, Any]) -> None:
    credits_path = project_dir / "assets" / "credits.md"
    credits_path.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        "# Production Credits & Asset Provenance",
        "",
        f"- **Project**: `{manifest['slug']}`（{manifest.get('title', '')} — {manifest.get('subtitle', '')}）",
        f"- **Updated**: {date.today().isoformat()}",
        f"- **Provider / Default Model**: `{manifest.get('provider', 'flow')}` / `{manifest.get('model', 'omni-1.2-flash')}`",
    ]
    if state.get("project_id"):
        lines.append(f"- **Flow Project ID**: `{state['project_id']}`")
    lines.extend(["", "## Generated Clips", ""])
    for shot in manifest.get("shots", []):
        sid = shot["id"]
        rec = state.get("shots", {}).get(sid, {})
        mid = rec.get("media_id") or "local/existing"
        lines.append(
            f"- `Shot {sid}` (`{shot.get('mode', 'i2v')}`, `{shot.get('duration', 8)}s`): `{shot['out']}` — media_id `{mid}`"
        )
    vo_cfg = manifest.get("voiceover") or {}
    if vo_cfg.get("enabled"):
        lines.extend(
            [
                "",
                "## Voiceover",
                "",
                f"- Synthesized via `gflow voice tts` (`{vo_cfg.get('provider', 'edge')}` / `{vo_cfg.get('voice', '')}`).",
            ]
        )
    credits_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description="Render manifest-driven dailies and optional VO.")
    parser.add_argument("project_dir", type=Path, help="Path to projects/<slug>")
    parser.add_argument("--manifest", default="manifest.json", help="Manifest filename inside project_dir")
    parser.add_argument("--only", help="Comma-separated shot IDs to render (e.g. 01,03)")
    parser.add_argument("--force", action="store_true", help="Re-render existing valid outputs")
    parser.add_argument("--dry-run", action="store_true", help="Validate and print plan without running")
    parser.add_argument("--max-credits", type=int, default=None, help="Optional per-shot credit cap")
    parser.add_argument("--voiceover-only", action="store_true", help="Only synthesize voiceover audio")
    parser.add_argument("--skip-voiceover", action="store_true", help="Skip voiceover synthesis")
    args = parser.parse_args()

    project_dir = args.project_dir.resolve()
    manifest_path = project_dir / args.manifest
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    state_path = project_dir / "work" / "flow_state.json"
    state = load_state(state_path)
    env = build_env()

    only_ids = {s.strip() for s in args.only.split(",") if s.strip()} if args.only else None
    shots = [s for s in manifest["shots"] if only_ids is None or s["id"] in only_ids]
    if not shots:
        raise SystemExit("No matching shots found in manifest.")

    if not args.skip_voiceover:
        render_voiceover(project_dir, manifest, shots, env, force=args.force, dry_run=args.dry_run)

    if not args.voiceover_only:
        provider = manifest.get("provider", "flow")
        if provider != "flow":
            raise NotImplementedError(f"Provider '{provider}' is not implemented yet.")
        for shot in shots:
            out_path = project_dir / shot["out"]
            if not args.force and probe_valid_media(out_path):
                print(f"[skip] Shot {shot['id']} exists and is valid: {out_path}", flush=True)
                continue
            render_shot_flow(
                project_dir=project_dir,
                manifest=manifest,
                shot=shot,
                state=state,
                env=env,
                max_credits=args.max_credits,
                dry_run=args.dry_run,
            )
            if not args.dry_run:
                save_state(state_path, state)
                write_credits(project_dir, manifest, state)

    print("Done.", flush=True)


if __name__ == "__main__":
    main()
