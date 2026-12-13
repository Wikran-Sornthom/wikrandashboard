#!/usr/bin/env python3
"""
thai_dub.py — พากย์เสียงไทยอัตโนมัติจากซับไตเติล (.srt) หรือไฟล์ข้อความ (.txt)

ใช้เสียง Neural ภาษาไทยของ Microsoft Edge TTS (ฟรี ไม่ต้องใช้ API key)
  - th-TH-PremwadeeNeural  (เสียงผู้หญิง)
  - th-TH-NiwatNeural      (เสียงผู้ชาย)

ตัวอย่างการใช้งาน
  # 1) พากย์ตามซับ แล้วรวมกับวิดีโอ (เสียงต้นฉบับเบาลงเป็นพื้นหลัง)
  python thai_dub.py subs_th.srt --video input.mp4 -o output_th.mp4

  # 2) พากย์ตามซับ ได้ไฟล์เสียงอย่างเดียว
  python thai_dub.py subs_th.srt -o dub_th.wav

  # 3) อ่านบทบรรยายจากไฟล์ข้อความ (ต่อเนื่อง ไม่ต้องมีเวลา)
  python thai_dub.py script.txt -o narration.mp3 --voice niwat

  # 4) ซับหลายผู้พูด: ใส่ชื่อผู้พูดหน้าบรรทัด เช่น  [M] สวัสดีครับ  /  [F] สวัสดีค่ะ
  python thai_dub.py subs_th.srt --video input.mp4 --mute-original -o out.mp4

ต้องมี: Python 3.9+, ffmpeg/ffprobe, และ  pip install edge-tts
"""
from __future__ import annotations

import argparse
import array
import asyncio
import re
import shutil
import subprocess
import sys
import tempfile
import wave
from dataclasses import dataclass
from pathlib import Path

try:
    import edge_tts
except ImportError:  # pragma: no cover
    edge_tts = None

SAMPLE_RATE = 24000

VOICES = {
    "premwadee": "th-TH-PremwadeeNeural",
    "female": "th-TH-PremwadeeNeural",
    "f": "th-TH-PremwadeeNeural",
    "niwat": "th-TH-NiwatNeural",
    "male": "th-TH-NiwatNeural",
    "m": "th-TH-NiwatNeural",
    "achara": "th-TH-AcharaNeural",
}


# ---------------------------------------------------------------- ซับไตเติล
@dataclass
class Cue:
    index: int
    start: float  # วินาที
    end: float
    text: str
    voice: str | None = None  # เสียงเฉพาะบรรทัด (จาก [M]/[F])


_TS = re.compile(r"(\d+):(\d{2}):(\d{2})[,.](\d{1,3})")
_SPEAKER = re.compile(r"^\s*\[(\w+)\]\s*")


def _ts(s: str) -> float:
    m = _TS.search(s)
    if not m:
        raise ValueError(f"รูปแบบเวลาไม่ถูกต้อง: {s!r}")
    h, mi, se, ms = m.groups()
    return int(h) * 3600 + int(mi) * 60 + int(se) + int(ms.ljust(3, "0")) / 1000


def clean_text(text: str) -> str:
    text = re.sub(r"<[^>]+>", "", text)        # แท็ก HTML เช่น <i>
    text = re.sub(r"\{[^}]*\}", "", text)       # แท็ก ASS เช่น {\an8}
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def parse_srt(content: str) -> list[Cue]:
    cues: list[Cue] = []
    blocks = re.split(r"\n\s*\n", content.replace("\r\n", "\n").replace("﻿", "").strip())
    for n, block in enumerate(blocks, 1):
        lines = [l for l in block.split("\n") if l.strip()]
        time_i = next((i for i, l in enumerate(lines) if "-->" in l), None)
        if time_i is None:
            continue
        a, b = lines[time_i].split("-->")
        text = clean_text(" ".join(lines[time_i + 1:]))
        voice = None
        m = _SPEAKER.match(text)
        if m:
            voice = VOICES.get(m.group(1).lower())
            text = text[m.end():].strip()
        if text:
            cues.append(Cue(n, _ts(a), _ts(b), text, voice))
    return cues


def parse_txt(content: str) -> list[Cue]:
    """ไฟล์ข้อความธรรมดา: แต่ละย่อหน้า/บรรทัด = 1 ช่วง เวลาจะถูกคำนวณต่อกัน"""
    cues = []
    for n, line in enumerate(l for l in content.splitlines() if l.strip()):
        text = clean_text(line)
        voice = None
        m = _SPEAKER.match(text)
        if m:
            voice = VOICES.get(m.group(1).lower())
            text = text[m.end():].strip()
        cues.append(Cue(n + 1, -1, -1, text, voice))
    return cues


# ---------------------------------------------------------------- เสียง
def run(cmd: list[str]) -> str:
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"คำสั่งล้มเหลว: {' '.join(cmd)}\n{r.stderr[-1500:]}")
    return r.stdout


def to_wav(src: Path, dst: Path, tempo: float = 1.0) -> None:
    """แปลงเป็น WAV mono 24kHz และเร่ง/ชะลอความเร็วด้วย atempo (ระดับเสียงไม่เพี้ยน)"""
    filters = []
    t = tempo
    while t > 2.0:
        filters.append("atempo=2.0"); t /= 2.0
    while t < 0.5:
        filters.append("atempo=0.5"); t /= 0.5
    if abs(t - 1.0) > 1e-3:
        filters.append(f"atempo={t:.4f}")
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-i", str(src)]
    if filters:
        cmd += ["-af", ",".join(filters)]
    cmd += ["-ac", "1", "-ar", str(SAMPLE_RATE), "-sample_fmt", "s16", str(dst)]
    run(cmd)


def wav_duration(path: Path) -> float:
    with wave.open(str(path)) as w:
        return w.getnframes() / w.getframerate()


async def synth(text: str, voice: str, rate: str, pitch: str, out: Path, retries: int = 3) -> None:
    for attempt in range(retries):
        try:
            await edge_tts.Communicate(text, voice, rate=rate, pitch=pitch).save(str(out))
            if out.exists() and out.stat().st_size > 0:
                return
        except Exception as e:  # noqa: BLE001
            if attempt == retries - 1:
                raise RuntimeError(f"สังเคราะห์เสียงไม่สำเร็จ: {text[:40]!r}: {e}") from e
        await asyncio.sleep(1.5 * (attempt + 1))


def join_with_pauses(parts: list[Path], out: Path, pause: float, workdir: Path) -> None:
    """ต่อเสียงหลายท่อนเป็นไฟล์เดียว คั่นด้วยความเงียบ (ใช้กับเครื่องหมาย / ในบท)"""
    silence = bytes(2 * int(pause * SAMPLE_RATE))
    frames = []
    for k, part in enumerate(parts):
        wav = part.with_suffix(".wav")
        to_wav(part, wav)
        with wave.open(str(wav)) as w:
            frames.append(w.readframes(w.getnframes()))
    with wave.open(str(out), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(SAMPLE_RATE)
        w.writeframes(silence.join(frames))


async def synth_all(cues, args, workdir: Path) -> list[Path]:
    sem = asyncio.Semaphore(args.concurrency)
    raw: list[Path] = [workdir / f"raw_{c.index:05d}.wav" for c in cues]
    done = 0

    async def one(i: int, c: Cue):
        nonlocal done
        pieces = [t.strip() for t in c.text.split("/") if t.strip()]
        parts = [workdir / f"raw_{c.index:05d}_{k:02d}.mp3" for k in range(len(pieces))]
        async with sem:
            for text, part in zip(pieces, parts):
                await synth(text, c.voice or args.voice, args.rate, args.pitch, part)
        join_with_pauses(parts, raw[i], args.pause, workdir)
        done += 1
        print(f"\r  สังเคราะห์เสียง {done}/{len(cues)}", end="", file=sys.stderr, flush=True)

    await asyncio.gather(*(one(i, c) for i, c in enumerate(cues)))
    print(file=sys.stderr)
    return raw


def build_timeline(cues: list[Cue], raw: list[Path], args, workdir: Path) -> Path:
    """จัดวางคลิปเสียงแต่ละช่วงลงบนไทม์ไลน์ (เร่งความเร็วถ้ายาวเกินช่วงเวลาซับ)"""
    clips: list[tuple[float, array.array]] = []
    cursor = 0.0
    warnings = 0
    for i, c in enumerate(cues):
        wav = workdir / f"cue_{c.index:05d}.wav"
        to_wav(raw[i], wav)
        dur = wav_duration(wav)

        if c.start < 0:  # โหมดข้อความ: ต่อกันไปเรื่อย ๆ
            c.start, c.end = cursor, cursor + dur
            cursor = c.end + args.gap
        else:
            # ช่องว่างที่ใช้ได้ = ถึงต้นซับถัดไป (ไม่ใช่แค่เวลาจบของซับนี้)
            nxt = cues[i + 1].start if i + 1 < len(cues) else c.end + 2.0
            slot = max(c.end, min(nxt, c.end + args.overflow)) - c.start
            if slot > 0 and dur > slot:
                tempo = dur / slot
                if tempo > args.max_speed:
                    warnings += 1
                    print(f"  ⚠ ซับ #{c.index} ยาวเกินไป (ต้องเร่ง {tempo:.2f}x, จำกัดไว้ {args.max_speed}x)",
                          file=sys.stderr)
                    tempo = args.max_speed
                to_wav(raw[i], wav, tempo)

        with wave.open(str(wav)) as w:
            samples = array.array("h", w.readframes(w.getnframes()))
        if sys.byteorder == "big":
            samples.byteswap()
        clips.append((c.start, samples))

    total = max(int(s * SAMPLE_RATE) + len(a) for s, a in clips) + SAMPLE_RATE // 2
    mix = array.array("i", bytes(4 * total))
    for start, a in clips:
        off = int(start * SAMPLE_RATE)
        for j, v in enumerate(a):
            mix[off + j] += v
    out = array.array("h", (max(-32768, min(32767, v)) for v in mix))
    if sys.byteorder == "big":
        out.byteswap()

    dub = workdir / "dub.wav"
    with wave.open(str(dub), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(SAMPLE_RATE)
        w.writeframes(out.tobytes())
    if warnings:
        print(f"  มี {warnings} ช่วงที่เสียงอาจล้นเกินซับ ลองย่อข้อความหรือเพิ่ม --max-speed", file=sys.stderr)
    return dub


def has_audio(video: str) -> bool:
    out = run(["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", "stream=index", "-of", "csv=p=0", video])
    return bool(out.strip())


def export(dub: Path, args) -> None:
    out = Path(args.output)
    if args.video and not args.mute_original and not has_audio(args.video):
        print("  วิดีโอไม่มีเสียงต้นฉบับ — ใส่เสียงพากย์อย่างเดียว", file=sys.stderr)
        args.mute_original = True
    if args.video:
        cmd = ["ffmpeg", "-y", "-loglevel", "error", "-i", args.video, "-i", str(dub)]
        if args.mute_original:
            cmd += ["-map", "0:v:0", "-map", "1:a:0"]
        else:
            cmd += ["-filter_complex",
                    f"[0:a]volume={args.bg_volume}[bg];[1:a]volume={args.dub_volume}[d];"
                    f"[bg][d]amix=inputs=2:duration=first:normalize=0[a]",
                    "-map", "0:v:0", "-map", "[a]"]
        cmd += ["-c:v", "copy", "-c:a", "aac", "-b:a", "192k", str(out)]
        try:
            run(cmd)
        except RuntimeError:
            if args.mute_original:
                raise
            print("  วิดีโอไม่มีเสียงต้นฉบับ — ใช้เสียงพากย์อย่างเดียว", file=sys.stderr)
            args.mute_original = True
            export(dub, args)
            return
    elif out.suffix.lower() == ".wav":
        shutil.copy(dub, out)
    else:
        run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(dub), "-b:a", "192k", str(out)])
    print(f"✅ เสร็จแล้ว: {out}", file=sys.stderr)


# ---------------------------------------------------------------- main
def main(argv=None) -> None:
    p = argparse.ArgumentParser(description="พากย์เสียงไทยอัตโนมัติจาก .srt / .txt")
    p.add_argument("input", help="ไฟล์ซับ .srt หรือข้อความ .txt (ภาษาไทย)")
    p.add_argument("-o", "--output", required=True, help="ไฟล์ผลลัพธ์ (.mp4 ถ้ามี --video, หรือ .wav/.mp3)")
    p.add_argument("--video", help="วิดีโอต้นฉบับที่จะใส่เสียงพากย์")
    p.add_argument("--voice", default="premwadee", help="premwadee | niwat | achara | หรือชื่อเสียง Edge TTS เต็ม")
    p.add_argument("--rate", default="+0%", help="ความเร็วพูดพื้นฐาน เช่น +10%%, -5%%")
    p.add_argument("--pitch", default="+0Hz", help="ระดับเสียง เช่น +5Hz, -10Hz")
    p.add_argument("--max-speed", type=float, default=1.6, help="เร่งเสียงได้สูงสุดกี่เท่าเพื่อให้พอดีซับ (ค่าเริ่ม 1.6)")
    p.add_argument("--overflow", type=float, default=0.6, help="ยอมให้เสียงล้นเวลาจบซับได้กี่วินาที ถ้าไม่ชนซับถัดไป")
    p.add_argument("--pause", type=float, default=0.3, help="ความยาวช่วงหยุดตรงเครื่องหมาย / ในบท (วินาที)")
    p.add_argument("--gap", type=float, default=0.35, help="เว้นช่วงระหว่างประโยค (โหมด .txt)")
    p.add_argument("--mute-original", action="store_true", help="ตัดเสียงต้นฉบับออกทั้งหมด")
    p.add_argument("--bg-volume", type=float, default=0.15, help="ความดังเสียงต้นฉบับ (0-1)")
    p.add_argument("--dub-volume", type=float, default=1.0, help="ความดังเสียงพากย์")
    p.add_argument("--concurrency", type=int, default=4, help="จำนวนประโยคที่สังเคราะห์พร้อมกัน")
    p.add_argument("--keep-temp", action="store_true", help="เก็บไฟล์ชั่วคราวไว้ดู")
    args = p.parse_args(argv)

    if edge_tts is None:
        sys.exit("กรุณาติดตั้งก่อน:  pip install edge-tts")
    for tool in ("ffmpeg", "ffprobe"):
        if not shutil.which(tool):
            sys.exit(f"ไม่พบ {tool} — กรุณาติดตั้ง ffmpeg")
    args.voice = VOICES.get(args.voice.lower(), args.voice)

    src = Path(args.input)
    content = src.read_text(encoding="utf-8-sig")
    cues = parse_srt(content) if src.suffix.lower() in (".srt", ".vtt") else parse_txt(content)
    if not cues:
        sys.exit("ไม่พบข้อความในไฟล์")
    cues.sort(key=lambda c: c.start)
    print(f"🎙  {len(cues)} ช่วง | เสียง {args.voice}", file=sys.stderr)

    workdir = Path(tempfile.mkdtemp(prefix="thai_dub_"))
    try:
        raw = asyncio.run(synth_all(cues, args, workdir))
        dub = build_timeline(cues, raw, args, workdir)
        export(dub, args)
    finally:
        if args.keep_temp:
            print(f"  ไฟล์ชั่วคราว: {workdir}", file=sys.stderr)
        else:
            shutil.rmtree(workdir, ignore_errors=True)


if __name__ == "__main__":
    main()
