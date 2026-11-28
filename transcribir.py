"""Transcribe audio or video files to JSON with faster-whisper, locally on the GPU.

Uso / usage:
    python -I transcribir.py <archivo_o_carpeta> <carpeta_json> [nombre1,nombre2]

- Acepta un archivo o una carpeta (.mov .mp4 .mkv .webm .m4a .mp3 .wav .ogg .flac).
- Salta los archivos que ya tienen su JSON, así que se puede cortar y retomar.
- Solo decodifica el audio (ffmpeg -vn), nunca la imagen.
- Protección térmica para portátiles: entre archivos espera a que la GPU baje de FRIA °C y,
  si a mitad de un archivo llega a CALIENTE °C, se detiene hasta REANUDA °C. ENFRIAR=0 la desactiva.

Variables de entorno opcionales:
    IDIOMA (es), MODELO (large-v3), DISPOSITIVO (cuda), PRECISION (float16),
    PROMPT  texto de contexto para Whisper,
    HOTWORDS  vocabulario técnico separado por comas.
Ambos se guardan en cada JSON para que armar.py descarte lo que se cuele en los silencios.
"""
import glob
import importlib.util
import json
import os
import subprocess
import sys
import time

import numpy as np


def preparar_cuda():
    """En Windows, los paquetes nvidia-cublas-cu12 / nvidia-cudnn-cu12 traen DLLs que deben ir al PATH
    antes de importar faster_whisper. Se buscan donde pip los instaló, sin rutas fijas."""
    spec = importlib.util.find_spec("nvidia")
    if not spec or not spec.submodule_search_locations:
        return
    for base in spec.submodule_search_locations:
        for sub in ("cublas", "cudnn", "cuda_nvrtc"):
            p = os.path.join(base, sub, "bin")
            if os.path.isdir(p):
                os.environ["PATH"] = p + os.pathsep + os.environ["PATH"]
                if hasattr(os, "add_dll_directory"):
                    os.add_dll_directory(p)


preparar_cuda()
from faster_whisper import WhisperModel  # noqa: E402  (después de preparar el PATH)

EXT = (".mov", ".mp4", ".mkv", ".webm", ".m4a", ".mp3", ".wav", ".ogg", ".flac")
IDIOMA = os.environ.get("IDIOMA", "es")
MODELO = os.environ.get("MODELO", "large-v3")
DISPOSITIVO = os.environ.get("DISPOSITIVO", "cuda")
PRECISION = os.environ.get("PRECISION", "float16")
PROMPT = os.environ.get("PROMPT") or None
HOT = os.environ.get("HOTWORDS") or None

FRIA, CALIENTE, REANUDA = 60, 78, 65
ENFRIAR = os.environ.get("ENFRIAR", "1") != "0"


def decode(path):
    """Audio a 16 kHz mono float32 con ffmpeg (la versión 19 de PyAV falla en decode_audio)."""
    cmd = ["ffmpeg", "-nostdin", "-v", "error", "-i", path, "-vn", "-map", "0:a:0",
           "-ac", "1", "-ar", "16000", "-f", "s16le", "-"]
    raw = subprocess.run(cmd, capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.int16).astype(np.float32) / 32768.0


def temp_gpu():
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=temperature.gpu", "--format=csv,noheader"],
                             capture_output=True, text=True, timeout=10).stdout
        return int(out.strip().splitlines()[0])
    except Exception:
        return 0  # sin nvidia-smi no hay protección térmica


def esperar_bajo(limite, motivo):
    t = temp_gpu()
    if not ENFRIAR or t < limite:
        return
    t0 = time.time()
    print(f"  pausa ({motivo}): GPU a {t} C, esperando < {limite} C", flush=True)
    while t >= limite:
        time.sleep(15)
        t = temp_gpu()
    print(f"  reanuda tras {(time.time() - t0) / 60:.1f} min (GPU a {t} C)", flush=True)


def hora_inicio(path):
    """Hora de grabación guardada por el teléfono (videos de iPhone), si existe."""
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries",
                          "format_tags=com.apple.quicktime.creationdate", "-of", "csv=p=0", path],
                         capture_output=True, text=True).stdout.strip()
    return out[11:16] if len(out) >= 16 else "?"


def main():
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    src, out_dir = sys.argv[1], sys.argv[2]
    solo = sys.argv[3].split(",") if len(sys.argv) > 3 and sys.argv[3] else None
    os.makedirs(out_dir, exist_ok=True)

    if os.path.isfile(src):
        files = [src]
    else:  # glob de Python: resuelve bien los nombres con tildes en Windows
        files = sorted(f for f in glob.glob(os.path.join(src, "*")) if f.lower().endswith(EXT))
    if not files:
        sys.exit(f"No hay archivos de audio o video en {src}")

    model = WhisperModel(MODELO, device=DISPOSITIVO, compute_type=PRECISION)

    for f in files:
        name = os.path.splitext(os.path.basename(f))[0]
        if solo and name not in solo:
            continue
        outp = os.path.join(out_dir, name + ".json")
        if os.path.exists(outp):
            continue
        esperar_bajo(FRIA, "entre archivos")
        t0 = time.time()
        audio = decode(f)
        dur = len(audio) / 16000
        # vad_filter=False: con VAD se perdieron partes habladas en voz baja (29 min en una prueba).
        # condition_on_previous_text=False evita que una alucinación se arrastre al resto del audio.
        segs, _ = model.transcribe(
            audio, language=IDIOMA, beam_size=5, vad_filter=False,
            condition_on_previous_text=False, initial_prompt=PROMPT, hotwords=HOT,
        )
        rows, revisado = [], time.time()
        for s in segs:  # el generador es perezoso: dormir aquí detiene la GPU
            rows.append({"start": s.start, "end": s.end, "text": s.text, "avg_logprob": s.avg_logprob,
                         "no_speech_prob": s.no_speech_prob, "compression_ratio": s.compression_ratio})
            if time.time() - revisado > 20:
                revisado = time.time()
                if temp_gpu() >= CALIENTE:
                    esperar_bajo(REANUDA, f"a mitad de {name}")
        with open(outp + ".tmp", "w", encoding="utf-8") as fh:
            json.dump({"file": os.path.basename(f), "duration": dur, "start_local": hora_inicio(f),
                       "prompt": PROMPT or "", "hotwords": HOT or "", "segments": rows},
                      fh, ensure_ascii=False, indent=1)
        os.replace(outp + ".tmp", outp)  # escritura atómica: un corte no deja JSON a medias
        print(f"{name}: {dur / 60:.1f} min de audio en {(time.time() - t0) / 60:.1f} min, "
              f"{len(rows)} segmentos", flush=True)

    print("FIN", flush=True)


if __name__ == "__main__":
    main()
