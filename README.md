# transcriptor-whisper

Local transcription of long recordings (classes, meetings, courses) with [faster-whisper](https://github.com/SYSTRAN/faster-whisper) on your own GPU, so audio never leaves your computer. It turns hours of audio or video into a clean Markdown or Word document with timestamps.

*Transcripción local de grabaciones largas con Whisper en tu propia GPU, sin subir el audio a internet. Resumen en español al final.*

I built it to transcribe multi-day courses (about 22 hours of video across 50 files). The raw Whisper output needed a lot of cleanup, so most of this project is the cleanup.

## Pipeline

```
videos / audios  ──transcribir.py──▶  one JSON per file  ──armar.py──▶  transcript.md  ──md_a_docx.py──▶  transcript.docx
                    (GPU, resumable)    (raw segments)      (cleanup + rules)               (Word)
```

| Script | What it does |
|---|---|
| `transcribir.py` | Transcribes a file or a whole folder to JSON with `large-v3` on CUDA. Resumable: it skips files that already have a JSON. Only the audio track is decoded (`ffmpeg -vn`). Writes atomically, so an interrupted run never leaves a half-written file. |
| `armar.py` | Filters hallucinations and junk segments, collapses repetition loops, groups segments into timestamped paragraphs, and applies an ordered list of regex correction rules. Afterwards it reports which rules matched nothing, which is how typos in the rules get caught. |
| `md_a_docx.py` | Converts the Markdown (headings, bullets, tables, bold, timestamps) to a formatted `.docx`. |

## Things I learned the hard way

- **Thermal protection.** On a laptop (RTX 3060, 6 GB) long runs pushed the GPU to unsafe temperatures. `transcribir.py` reads `nvidia-smi` and waits for the GPU to cool down between files. If it reaches 78 °C mid-file, it pauses until 65 °C. Because the faster-whisper generator is lazy, sleeping inside the loop really stops the GPU. This costs about 20 % more time. Set `ENFRIAR=0` to disable it.
- **Don't use `vad_filter=True` for classes.** In my tests it silently dropped quietly spoken parts, including 29 minutes of a practical session. I use `vad_filter=False` with `condition_on_previous_text=False`.
- **Hallucinations in silence.** Whisper invents phrases like "thanks for watching / subscribe" and copies the `initial_prompt` or `hotwords` into silent stretches. `transcribir.py` stores the prompt and hotwords in every JSON so that `armar.py` can drop segments made only of that vocabulary.
- **Swallowed windows.** With VAD off, Whisper sometimes returns one short segment covering a whole 30 s window and loses what was said in it. Finding 30 s segments with very little text and re-transcribing that stretch fixes it.
- **Hotwords help a lot** with technical vocabulary, but a final manual review is still needed for proper names.
- **On battery the GPU is capped** (25 W on my laptop) and runs about 3× slower: roughly 2.3× real time instead of 8×.
- **Windows specifics.** CUDA DLLs from `nvidia-cublas-cu12` / `nvidia-cudnn-cu12` must be on the `PATH` before importing faster-whisper, and the script finds them automatically. PyAV 19 fails in `decode_audio`, so audio is decoded with ffmpeg into a numpy array. File names with accents break some shell tools, so paths are resolved with Python's `glob`.

## Usage

Requires Python 3.10+, ffmpeg on the PATH and an NVIDIA GPU (or set `DISPOSITIVO=cpu PRECISION=int8`, which is much slower).

```bash
pip install -r requirements.txt

# 1. Transcribe (resumable)
PROMPT="Meeting about the ERP rollout." HOTWORDS="Odoo, PostgreSQL, invoice" \
  python -I transcribir.py ./recordings ./json

# 2. Clean up and build Markdown
python -I armar.py ./json transcript.md reglas.ejemplo.txt "" "Weekly meeting"

# 3. Optional: Word document
python -I md_a_docx.py transcript.md transcript.docx
```

Environment variables: `IDIOMA` (default `es`), `MODELO` (`large-v3`), `DISPOSITIVO` (`cuda`), `PRECISION` (`float16`), `PROMPT`, `HOTWORDS`, `ENFRIAR`.

Correction rules (`reglas.ejemplo.txt`) use one rule per line in the form `python regex => replacement`, applied in order.

## Resumen en español

Transcribe audios y videos largos con Whisper `large-v3` en tu GPU, sin subir nada a internet:

- se puede cortar y retomar;
- protege la GPU de la temperatura en portátiles;
- limpia las alucinaciones típicas de Whisper;
- corrige términos con reglas regex;
- entrega la transcripción en Markdown o Word, con marcas de tiempo.

Los comentarios del código están en español.

## License

MIT
