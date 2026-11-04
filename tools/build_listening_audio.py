"""聞き流し用の音声ファイル（MP3）を作るスクリプト

使い方:
  python tools/build_listening_audio.py            # 全級
  python tools/build_listening_audio.py 5 pre2     # 指定した級だけ

入力: listening/src/{級}.json   … 単語リスト [{en, pos, ja, def, ex, exJa}, ...]
出力: listening/audio/{級}_{番号}.mp3 … 50語ごとの音声
      listening/{級}.json         … アプリが読む目次（各単語の再生開始秒つき）

必要なもの: pip install edge-tts imageio-ffmpeg（インターネット接続が必要）
読み上げた音声は一時保存（キャッシュ）するので、単語を足したときは新しい分だけ作り直される。
"""
import asyncio
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import edge_tts
import imageio_ffmpeg

ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = ROOT / "listening" / "src"
OUT_DIR = ROOT / "listening"
AUDIO_DIR = OUT_DIR / "audio"
# キャッシュはGoogleドライブ外（Cドライブ）に置く
CACHE_DIR = Path(os.environ.get("LOCALAPPDATA", ROOT)) / "eiken_tts_cache"

LEVELS = ["5", "4", "3", "pre2", "2", "pre1", "1"]
CHUNK_SIZE = 50
VOICE_EN = "en-US-JennyNeural"
VOICE_JA = "ja-JP-NanamiNeural"
SAMPLE_RATE = 24000          # edge-tts の出力と同じ
BITRATE = "32k"              # 音声なのでこれで十分（1級あたり約25MB）
PARALLEL = 6

# 1単語の流れ: (読み上げる項目, 声, 後ろの無音秒)
SEQUENCE = [
    ("en", VOICE_EN, 0.7),
    ("ja", VOICE_JA, 0.7),
    ("def", VOICE_EN, 0.7),
    ("ex", VOICE_EN, 1.4),
]

FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()


def cache_path(text, voice):
    h = hashlib.sha1(f"{voice}|{text}".encode("utf-8")).hexdigest()
    return CACHE_DIR / f"{h}.mp3"


async def tts_one(text, voice, sem):
    path = cache_path(text, voice)
    if path.exists() and path.stat().st_size > 0:
        return
    async with sem:
        for attempt in range(5):
            try:
                tmp = path.with_suffix(".part")
                await edge_tts.Communicate(text, voice).save(str(tmp))
                if tmp.stat().st_size == 0:
                    raise RuntimeError("空の音声")
                tmp.replace(path)
                return
            except Exception as e:  # 通信エラーは少し待って再試行
                if attempt == 4:
                    raise RuntimeError(f"音声作成に失敗: {text!r} ({e})")
                await asyncio.sleep(2 * (attempt + 1))


def decode_pcm(mp3_path):
    """MP3 → 生の音声データ（24kHz・モノラル・16bit）"""
    r = subprocess.run(
        [FFMPEG, "-v", "error", "-i", str(mp3_path), "-f", "s16le",
         "-ac", "1", "-ar", str(SAMPLE_RATE), "pipe:1"],
        capture_output=True, check=True)
    return r.stdout


def silence(sec):
    return b"\x00\x00" * int(SAMPLE_RATE * sec)


def encode_mp3(pcm, out_path):
    tmp = out_path.with_suffix(".part.mp3")
    subprocess.run(
        [FFMPEG, "-v", "error", "-y", "-f", "s16le", "-ar", str(SAMPLE_RATE),
         "-ac", "1", "-i", "pipe:0", "-codec:a", "libmp3lame", "-b:a", BITRATE, str(tmp)],
        input=pcm, check=True)
    tmp.replace(out_path)


async def build_level(level):
    src = SRC_DIR / f"{level}.json"
    words = json.loads(src.read_text(encoding="utf-8"))
    print(f"[{level}] {len(words)}語 音声を準備中…", flush=True)

    sem = asyncio.Semaphore(PARALLEL)
    jobs = [tts_one(w[key], voice, sem) for w in words for key, voice, _ in SEQUENCE]
    await asyncio.gather(*jobs)

    # 50語ずつに区切る。最後の端数が少ないとき（20語未満）は前のパートにまとめる
    starts = list(range(0, len(words), CHUNK_SIZE))
    if len(starts) > 1 and len(words) - starts[-1] < 20:
        starts.pop()
    bounds = list(zip(starts, starts[1:] + [len(words)]))

    chunks = []
    out_words = []
    for idx, (ci, end) in enumerate(bounds, start=1):
        part = words[ci:end]
        fname = f"{level}_{idx:02d}.mp3"
        pcm = bytearray(silence(0.5))
        for w in part:
            start = len(pcm) / 2 / SAMPLE_RATE
            for key, voice, gap in SEQUENCE:
                pcm += decode_pcm(cache_path(w[key], voice))
                pcm += silence(gap)
            out_words.append({**w, "c": idx - 1, "t": round(start, 2)})
        encode_mp3(bytes(pcm), AUDIO_DIR / fname)
        dur = round(len(pcm) / 2 / SAMPLE_RATE, 1)
        chunks.append({"file": f"audio/{fname}", "from": ci + 1,
                       "to": ci + len(part), "dur": dur})
        print(f"[{level}] {fname} {ci + 1}〜{ci + len(part)}語目 {dur / 60:.1f}分", flush=True)

    # 区切りが変わって使われなくなった、この級の古い音声ファイルを片付ける
    used = {Path(c["file"]).name for c in chunks}
    for old in AUDIO_DIR.glob(f"{level}_*.mp3"):
        if old.name not in used:
            old.unlink()

    manifest = {"level": level, "chunks": chunks, "words": out_words}
    (OUT_DIR / f"{level}.json").write_text(
        json.dumps(manifest, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


async def main():
    targets = sys.argv[1:] or LEVELS
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    AUDIO_DIR.mkdir(parents=True, exist_ok=True)
    for lv in targets:
        if lv not in LEVELS:
            sys.exit(f"不明な級: {lv}（使えるのは {LEVELS}）")
        await build_level(lv)
    print("完了")


if __name__ == "__main__":
    asyncio.run(main())
