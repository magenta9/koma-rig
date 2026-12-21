"""Manifest-driven master assembly, audio loudness mastering, Skia titles/subtitles, and review.

Usage:
  uv run python scripts/assemble.py projects/<slug>
  uv run python scripts/assemble.py projects/<slug> --manifest manifest.json --no-review
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
from pathlib import Path
from typing import Any

import skia as sk

REPO_ROOT = Path(__file__).resolve().parent.parent
REVIEW_SCRIPT = REPO_ROOT / ".agents/skills/cinetic-studio/scripts/review.py"


def run(cmd: list[str], capture: bool = False) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, check=True, capture_output=capture, text=True)


def probe_duration(path: Path) -> float:
    res = run(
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
        capture=True,
    )
    return float(res.stdout.strip())


def measure_lufs(path: Path) -> float | None:
    res = subprocess.run(
        [
            "ffmpeg",
            "-hide_banner",
            "-i",
            str(path),
            "-filter_complex",
            "ebur128=peak=true",
            "-f",
            "null",
            "-",
        ],
        capture_output=True,
        text=True,
    )
    matches = re.findall(r"I:\s*(-?[\d.]+)\s*LUFS", res.stderr)
    return float(matches[-1]) if matches else None


def load_typeface(bold: bool = False) -> sk.Typeface:
    mgr = sk.FontMgr()
    style = sk.FontStyle.Bold() if bold else sk.FontStyle.Normal()
    for family in ("Hiragino Sans GB", "PingFang SC", "Heiti SC", "STHeiti", "Arial Unicode MS"):
        tf = mgr.matchFamilyStyle(family, style)
        if tf is not None:
            return tf
    return sk.Typeface.MakeDefault()


def render_caption_png(text: str, w: int, h: int, out_path: Path) -> None:
    surface = sk.Surface(w, h)
    canvas = surface.getCanvas()
    canvas.clear(sk.ColorTRANSPARENT)

    grad_h = int(h * 0.22)
    grad_paint = sk.Paint(
        Shader=sk.GradientShader.MakeLinear(
            points=[(0, h - grad_h), (0, h)],
            colors=[sk.Color4f(0.04, 0.05, 0.06, 0.0), sk.Color4f(0.04, 0.05, 0.06, 0.72)],
        )
    )
    canvas.drawRect(sk.Rect.MakeXYWH(0, h - grad_h, w, grad_h), grad_paint)

    font_size = max(24.0, round(h * 0.047))
    font = sk.Font(load_typeface(bold=False), font_size)
    font.setSubpixel(True)
    font.setEdging(sk.Font.Edging.kAntiAlias)

    lines = text.split("\n")
    line_step = font_size * 1.38
    base_y = h - max(36.0, h * 0.06) - (len(lines) - 1) * line_step

    shadow = sk.Paint(
        Color=sk.ColorSetARGB(210, 8, 10, 14),
        AntiAlias=True,
        ImageFilter=sk.ImageFilters.Blur(3.0, 3.0),
    )
    ink = sk.Paint(Color=sk.ColorSetARGB(244, 242, 238, 228), AntiAlias=True)

    for idx, line in enumerate(lines):
        blob = sk.TextBlob.MakeFromString(line, font)
        bounds = blob.bounds()
        x = (w - bounds.width()) / 2.0 - bounds.left()
        y = base_y + idx * line_step
        canvas.drawTextBlob(blob, x, y + 2.0, shadow)
        canvas.drawTextBlob(blob, x, y, ink)

    surface.makeImageSnapshot().save(str(out_path), sk.kPNG)


def render_title_card_png(
    w: int,
    h: int,
    out_path: Path,
    title: str,
    subtitle: str = "",
    kicker: str = "",
) -> None:
    surface = sk.Surface(w, h)
    canvas = surface.getCanvas()
    canvas.clear(sk.ColorSetARGB(255, 14, 16, 19))

    kicker_font = sk.Font(load_typeface(bold=False), max(18.0, round(h * 0.028)))
    title_font = sk.Font(load_typeface(bold=True), max(38.0, round(h * 0.075)))
    sub_font = sk.Font(load_typeface(bold=False), max(22.0, round(h * 0.038)))
    for f in (kicker_font, title_font, sub_font):
        f.setSubpixel(True)
        f.setEdging(sk.Font.Edging.kAntiAlias)

    rule_w = max(72.0, w * 0.07)
    rule_y = h / 2.0 + (10.0 if subtitle else 28.0)

    canvas.drawLine(
        (w - rule_w) / 2.0,
        rule_y,
        (w + rule_w) / 2.0,
        rule_y,
        sk.Paint(Color=sk.ColorSetARGB(205, 158, 123, 59), StrokeWidth=1.5, AntiAlias=True),
    )

    title_blob = sk.TextBlob.MakeFromString(title, title_font)
    tb = title_blob.bounds()
    tx = (w - tb.width()) / 2.0 - tb.left()
    ty = rule_y - 26.0
    canvas.drawTextBlob(
        title_blob,
        tx,
        ty,
        sk.Paint(Color=sk.ColorSetARGB(245, 242, 238, 228), AntiAlias=True),
    )

    if kicker:
        k_blob = sk.TextBlob.MakeFromString(kicker, kicker_font)
        kb = k_blob.bounds()
        kx = (w - kb.width()) / 2.0 - kb.left()
        ky = ty - tb.height() - 22.0
        canvas.drawTextBlob(
            k_blob,
            kx,
            ky,
            sk.Paint(Color=sk.ColorSetARGB(215, 184, 150, 88), AntiAlias=True),
        )

    if subtitle:
        s_blob = sk.TextBlob.MakeFromString(subtitle, sub_font)
        sb = s_blob.bounds()
        sx = (w - sb.width()) / 2.0 - sb.left()
        sy = rule_y + 44.0
        canvas.drawTextBlob(
            s_blob,
            sx,
            sy,
            sk.Paint(Color=sk.ColorSetARGB(205, 198, 194, 184), AntiAlias=True),
        )

    surface.makeImageSnapshot().save(str(out_path), sk.kPNG)


def build_card_segment(png_path: Path, duration: float, w: int, h: int, fps: int, out_mp4: Path) -> None:
    fade_in = min(0.45, duration / 4.0)
    fade_out = min(0.55, duration / 4.0)
    vf = (
        f"fps={fps},scale={w}:{h}:flags=lanczos,setsar=1,"
        f"fade=t=in:st=0:d={fade_in:.2f},fade=t=out:st={duration - fade_out:.2f}:d={fade_out:.2f},"
        "setparams=color_primaries=bt709:color_trc=bt709:colorspace=bt709:range=tv"
    )
    run(
        [
            "ffmpeg",
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-loop",
            "1",
            "-t",
            f"{duration:.3f}",
            "-i",
            str(png_path),
            "-f",
            "lavfi",
            "-t",
            f"{duration:.3f}",
            "-i",
            "anullsrc=r=48000:cl=stereo",
            "-vf",
            vf,
            "-c:v",
            "libx264",
            "-preset",
            "medium",
            "-crf",
            "16",
            "-pix_fmt",
            "yuv420p",
            "-colorspace",
            "bt709",
            "-color_primaries",
            "bt709",
            "-color_trc",
            "bt709",
            "-color_range",
            "tv",
            "-x264-params",
            "colorprim=bt709:transfer=bt709:colormatrix=bt709",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-ar",
            "48000",
            "-ac",
            "2",
            str(out_mp4),
        ]
    )


def compute_gain_db(clip_path: Path, shot: dict[str, Any], default_target_lufs: float) -> float:
    if "gain_db" in shot and shot["gain_db"] is not None:
        return float(shot["gain_db"])
    target = float(shot.get("target_lufs", default_target_lufs))
    measured = measure_lufs(clip_path)
    if measured is None:
        return 0.0
    delta = target - measured
    return max(-12.0, min(16.0, delta))


def build_shot_segment(
    project_dir: Path,
    manifest: dict[str, Any],
    shot: dict[str, Any],
    idx: int,
    total_shots: int,
    with_overlays: bool,
    seg_dir: Path,
    overlay_dir: Path,
    out_mp4: Path,
) -> None:
    w = int(manifest.get("width", 1280))
    h = int(manifest.get("height", 720))
    fps = int(manifest.get("fps", 24))
    clip_path = project_dir / shot["out"]
    raw_dur = probe_duration(clip_path)
    target_dur = min(float(shot.get("duration", raw_dur)), raw_dur)
    target_frames = int(round(target_dur * fps))
    exact_dur = target_frames / fps

    gain_db = compute_gain_db(clip_path, shot, default_target_lufs=-18.0)

    inputs = ["-i", str(clip_path)]
    next_input_idx = 1
    filter_parts: list[str] = []

    # Video base
    v_chain = (
        f"[0:v]fps={fps},scale={w}:{h}:force_original_aspect_ratio=increase,"
        f"crop={w}:{h},setsar=1,trim=start_frame=0:end_frame={target_frames},setpts=PTS-STARTPTS"
    )
    if idx == 0 and not (with_overlays and (manifest.get("opening_card") or shot.get("chapter_card"))):
        v_chain += ",fade=t=in:st=0:d=0.45"
    elif with_overlays and shot.get("chapter_card"):
        v_chain += ",fade=t=in:st=0:d=0.35"

    if idx == total_shots - 1:
        v_chain += f",fade=t=out:st={max(0.0, exact_dur - 0.75):.3f}:d=0.75"
    filter_parts.append(f"{v_chain}[vbase]")
    prev_v = "vbase"

    # Optional captions
    if with_overlays and shot.get("captions"):
        for c_i, cap in enumerate(shot["captions"], start=1):
            png = overlay_dir / f"cap_{shot['id']}_{c_i}.png"
            render_caption_png(cap["text"], w, h, png)
            in_idx = next_input_idx
            next_input_idx += 1
            inputs.extend(["-loop", "1", "-t", f"{exact_dur:.3f}", "-i", str(png)])
            st = max(0.0, float(cap["start"]))
            en = min(exact_dur, float(cap["end"]))
            fd = min(0.30, max(0.05, (en - st) / 4.0))
            c_lbl = f"c{c_i}"
            o_lbl = f"ov{c_i}"
            filter_parts.append(
                f"[{in_idx}:v]format=rgba,"
                f"fade=t=in:st={st:.3f}:d={fd:.3f}:alpha=1,"
                f"fade=t=out:st={max(st, en - fd):.3f}:d={fd:.3f}:alpha=1[{c_lbl}]"
            )
            filter_parts.append(
                f"[{prev_v}][{c_lbl}]overlay=0:0:shortest=1:enable='between(t,{st:.3f},{en:.3f})'[{o_lbl}]"
            )
            prev_v = o_lbl

    filter_parts.append(
        f"[{prev_v}]setparams=color_primaries=bt709:color_trc=bt709:colorspace=bt709:range=tv[vout]"
    )

    # Audio base (diegetic SFX) + optional per-shot voiceover mix with gentle bed ducking
    vo_cfg = manifest.get("voiceover") or {}
    vo_path = project_dir / (shot.get("voiceover_file") or f"assets/audio/vo_{shot['id']}.mp3")
    use_vo = bool(with_overlays and vo_cfg.get("enabled") and vo_path.exists())

    fade_in_a = 0.30 if idx == 0 else 0.025
    fade_out_a = 0.80 if idx == total_shots - 1 else 0.025
    diegetic_duck = float(vo_cfg.get("duck_db", -7.5)) if use_vo else 0.0

    filter_parts.append(
        f"[0:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,"
        f"atrim=start=0:end={exact_dur:.3f},asetpts=PTS-STARTPTS,"
        f"volume={gain_db + diegetic_duck:+.1f}dB,"
        f"alimiter=limit=0.80:attack=2:release=35:level=disabled,"
        f"afade=t=in:st=0:d={fade_in_a:.3f},afade=t=out:st={max(0.0, exact_dur - fade_out_a):.3f}:d={fade_out_a:.3f}[adieg]"
    )

    if use_vo:
        vo_in_idx = next_input_idx
        next_input_idx += 1
        inputs.extend(["-i", str(vo_path)])
        vo_target = float(vo_cfg.get("target_lufs", -15.5))
        vo_meas = measure_lufs(vo_path)
        vo_gain = max(-10.0, min(14.0, (vo_target - vo_meas) if vo_meas is not None else 0.0))
        vo_delay_ms = int(round(float(shot.get("vo_offset", 0.35)) * 1000))
        vo_dur = probe_duration(vo_path)
        avail = max(0.5, exact_dur - vo_delay_ms / 1000.0 - 0.15)
        tempo_filter = ""
        if vo_dur > avail:
            ratio = min(1.22, vo_dur / avail)
            tempo_filter = f"atempo={ratio:.3f},"
        filter_parts.append(
            f"[{vo_in_idx}:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,"
            f"{tempo_filter}volume={vo_gain:+.1f}dB,"
            f"adelay={vo_delay_ms}|{vo_delay_ms},apad=whole_dur={exact_dur:.3f},"
            f"atrim=start=0:end={exact_dur:.3f},asetpts=PTS-STARTPTS[avo]"
        )
        filter_parts.append(
            "[adieg][avo]amix=inputs=2:duration=first:normalize=0,"
            "alimiter=limit=0.75:attack=2:release=40:level=disabled[aout]"
        )
    else:
        filter_parts.append("[adieg]alimiter=limit=0.75:attack=2:release=40:level=disabled[aout]")

    run(
        [
            "ffmpeg",
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            *inputs,
            "-filter_complex",
            ";".join(filter_parts),
            "-map",
            "[vout]",
            "-map",
            "[aout]",
            "-c:v",
            "libx264",
            "-preset",
            "medium",
            "-crf",
            "16",
            "-pix_fmt",
            "yuv420p",
            "-colorspace",
            "bt709",
            "-color_primaries",
            "bt709",
            "-color_trc",
            "bt709",
            "-color_range",
            "tv",
            "-x264-params",
            "colorprim=bt709:transfer=bt709:colormatrix=bt709",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-ar",
            "48000",
            "-ac",
            "2",
            str(out_mp4),
        ]
    )


def concat_segments(segments: list[Path], out_mp4: Path, fps: int) -> None:
    inputs: list[str] = []
    pairs: list[str] = []
    for i, seg in enumerate(segments):
        inputs.extend(["-i", str(seg)])
        pairs.append(f"[{i}:v][{i}:a]")
    fc = (
        f"{''.join(pairs)}concat=n={len(segments)}:v=1:a=1[vcat][araw];"
        "[vcat]setparams=color_primaries=bt709:color_trc=bt709:colorspace=bt709:range=tv[vout];"
        "[araw]alimiter=limit=0.75:attack=2:release=40:level=disabled[aout]"
    )
    run(
        [
            "ffmpeg",
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            *inputs,
            "-filter_complex",
            fc,
            "-map",
            "[vout]",
            "-map",
            "[aout]",
            "-r",
            str(fps),
            "-c:v",
            "libx264",
            "-preset",
            "slow",
            "-crf",
            "17",
            "-pix_fmt",
            "yuv420p",
            "-colorspace",
            "bt709",
            "-color_primaries",
            "bt709",
            "-color_trc",
            "bt709",
            "-color_range",
            "tv",
            "-x264-params",
            "colorprim=bt709:transfer=bt709:colormatrix=bt709",
            "-movflags",
            "+faststart",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-ar",
            "48000",
            "-ac",
            "2",
            str(out_mp4),
        ]
    )


def assemble_variant(project_dir: Path, manifest: dict[str, Any], with_overlays: bool, out_mp4: Path) -> None:
    tag = "master" if with_overlays else "clean"
    seg_dir = project_dir / "work" / f"segments_{tag}"
    overlay_dir = project_dir / "work" / "overlays"
    seg_dir.mkdir(parents=True, exist_ok=True)
    overlay_dir.mkdir(parents=True, exist_ok=True)

    w = int(manifest.get("width", 1280))
    h = int(manifest.get("height", 720))
    fps = int(manifest.get("fps", 24))
    shots = manifest["shots"]
    segments: list[Path] = []

    if with_overlays and (manifest.get("opening_card") or {}).get("enabled"):
        oc = manifest["opening_card"]
        png = overlay_dir / "opening_card.png"
        render_title_card_png(w, h, png, oc["title"], oc.get("subtitle", ""), oc.get("kicker", ""))
        seg = seg_dir / "000_opening.mp4"
        build_card_segment(png, float(oc.get("duration", 3.0)), w, h, fps, seg)
        segments.append(seg)

    for idx, shot in enumerate(shots):
        if with_overlays and shot.get("chapter_card"):
            cc = shot["chapter_card"]
            png = overlay_dir / f"chapter_{shot['id']}.png"
            render_title_card_png(w, h, png, cc["title"], cc.get("subtitle", ""), cc.get("kicker", ""))
            seg = seg_dir / f"{idx:03d}_a_chapter_{shot['id']}.mp4"
            build_card_segment(png, float(cc.get("duration", 2.5)), w, h, fps, seg)
            segments.append(seg)

        seg = seg_dir / f"{idx:03d}_b_shot_{shot['id']}.mp4"
        build_shot_segment(
            project_dir=project_dir,
            manifest=manifest,
            shot=shot,
            idx=idx,
            total_shots=len(shots),
            with_overlays=with_overlays,
            seg_dir=seg_dir,
            overlay_dir=overlay_dir,
            out_mp4=seg,
        )
        segments.append(seg)

    if with_overlays and (manifest.get("end_card") or {}).get("enabled"):
        ec = manifest["end_card"]
        png = overlay_dir / "end_card.png"
        render_title_card_png(w, h, png, ec["title"], ec.get("subtitle", ""), ec.get("kicker", ""))
        seg = seg_dir / "999_end_card.mp4"
        build_card_segment(png, float(ec.get("duration", 2.75)), w, h, fps, seg)
        segments.append(seg)

    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    print(f"Concatenating {len(segments)} segments -> {out_mp4}", flush=True)
    concat_segments(segments, out_mp4, fps=fps)


def main() -> None:
    parser = argparse.ArgumentParser(description="Assemble clean & deliverable masters from manifest.json")
    parser.add_argument("project_dir", type=Path, help="Path to projects/<slug>")
    parser.add_argument("--manifest", default="manifest.json", help="Manifest filename inside project_dir")
    parser.add_argument("--skip-clean", action="store_true", help="Skip master_clean.mp4")
    parser.add_argument("--no-review", action="store_true", help="Skip cinetic-studio review.py")
    args = parser.parse_args()

    project_dir = args.project_dir.resolve()
    manifest = json.loads((project_dir / args.manifest).read_text(encoding="utf-8"))
    renders = project_dir / "renders"
    w = int(manifest.get("width", 1280))
    h = int(manifest.get("height", 720))
    fps = int(manifest.get("fps", 24))

    if not args.skip_clean:
        clean_mp4 = renders / manifest.get("clean_output", "master_clean.mp4")
        assemble_variant(project_dir, manifest, with_overlays=False, out_mp4=clean_mp4)
        print(f"Clean master ready: {clean_mp4}", flush=True)

    master_mp4 = renders / manifest.get("master_output", "master.mp4")
    assemble_variant(project_dir, manifest, with_overlays=True, out_mp4=master_mp4)
    print(f"Deliverable master ready: {master_mp4}", flush=True)

    if not args.no_review and REVIEW_SCRIPT.exists():
        review_out = project_dir / "work" / "review_master"
        print("Running cinetic-studio review.py verification...", flush=True)
        run(
            [
                "uv",
                "run",
                "python",
                str(REVIEW_SCRIPT),
                str(master_mp4),
                "--web",
                "--max-peak",
                "-1.0",
                "--fps",
                str(fps),
                "--size",
                f"{w}x{h}",
                "--out",
                str(review_out),
            ]
        )


if __name__ == "__main__":
    main()
