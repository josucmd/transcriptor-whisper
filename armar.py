"""Limpia los segmentos de Whisper y arma una transcripción en Markdown (un solo archivo).

Uso / usage:
    python -I armar.py <carpeta_json> <salida.md> [reglas.txt] [resumenes.json] ["Título"]

- reglas.txt: una regla por línea, "regex de Python => reemplazo", aplicadas en orden.
  Al final se listan las reglas que no coincidieron con nada (ayuda a encontrar erratas).
- resumenes.json: {"nombre_archivo": ["tema", ["punto 1", "punto 2"]], ...} (opcional).

Limpieza que hace:
- descarta alucinaciones típicas ("gracias por ver el video", "suscríbete"...),
- descarta segmentos que son solo el prompt o las hotwords copiadas en un silencio,
- descarta segmentos con mucha probabilidad de silencio o texto repetitivo,
- colapsa palabras repetidas en bucle,
- agrupa los segmentos en párrafos con marca de tiempo [hh:mm:ss].
"""
import glob
import json
import os
import re
import sys

sys.stdout.reconfigure(encoding="utf-8")
if len(sys.argv) < 3:
    sys.exit(__doc__)
JSON_DIR, OUT_MD = sys.argv[1], sys.argv[2]
FIXES = sys.argv[3] if len(sys.argv) > 3 else ""
RES_PATH = sys.argv[4] if len(sys.argv) > 4 else ""
TITLE = sys.argv[5] if len(sys.argv) > 5 else "Transcripción"

HALLU = re.compile(
    r"gracias por ver|suscr[ií]bete|subt[ií]tulos? (realizados|por)|amara\.org|"
    r"no olvides suscribirte|dale like|nos vemos en el pr[oó]ximo video|"
    r"thanks? for watching|please subscribe",
    re.I,
)


def fmt(t):
    t = int(t)
    return f"{t // 3600:02d}:{t % 3600 // 60:02d}:{t % 60:02d}"


def collapse(text):
    """Whisper a veces repite una frase en bucle: deja como máximo 2 copias."""
    for n in range(6, 0, -1):
        pat = re.compile(r"((?:\b[\w¿?¡!,.'-]+\s+){%d})(?:\1){2,}" % n, re.I)
        text = pat.sub(r"\1\1", text + " ").strip()
    text = re.sub(r"\b(\w+)(?:[ ,]+\1\b){3,}", r"\1, \1", text, flags=re.I)
    return text


def norm(s):
    return re.sub(r"[^\w]+", " ", s.lower()).strip()


def junk(seg, prompt="", hot=()):
    t = seg["text"].strip()
    if prompt and t.startswith(prompt[:40]):  # el prompt inicial copiado al principio
        t = t[len(prompt):].strip()
    # resto del prompt o una hotword suelta: se cuelan en los silencios
    if prompt and len(norm(t).split()) >= 4 and norm(t) in norm(prompt):  # 4+ palabras: respeta respuestas cortas
        return True
    if norm(t) in hot:
        return True
    vocab = set(norm(prompt + " " + " ".join(hot)).split())
    palabras = norm(t).split()
    if vocab and len(palabras) >= 8 and set(palabras) <= vocab:  # mezcla larga de prompt y hotwords
        return True
    if not t or HALLU.search(t):
        return True
    words = re.findall(r"\w+", t.lower())
    if not words:
        return True
    if seg["no_speech_prob"] > 0.85 and seg["avg_logprob"] < -1.0:
        return True
    if seg["compression_ratio"] > 3.0 and len(set(words)) < 6:
        return True
    return False


fixes = []
if FIXES and os.path.exists(FIXES):
    with open(FIXES, encoding="utf-8") as fh:
        for line in fh:
            line = line.rstrip("\n")
            if not line.strip() or line.startswith("#") or "=>" not in line:
                continue
            a, b = line.split("=>", 1)
            fixes.append((re.compile(a.strip()), b.strip()))
HITS = {}

# Whisper pone mayúscula al inicio de cada segmento aunque la frase continúe.
# Estas palabras comunes del español vuelven a minúscula si van a mitad de frase.
MINUS = set("""Porque Y O Pero Entonces Que Sino Si De En El La Los Las Lo Con Para Por Es Esto Eso Esa Ese
Ahí Aquí Cuando Donde Como Usando Tienes Tú Uno Una Un Al Del Se Ya No Sí Ok Muy Bien Después Ahora Mañana
Hay Tengo Tenemos Vamos Recuerden Estamos Significa Hasta Desde Sobre Todo Me Tienen Nos Te""".split())


def tidy(text):
    def low(m):
        w = m.group(2)
        return m.group(1) + (w.lower() if w in MINUS else w)
    text = re.sub(r"([,a-záéíóúñ0-9] )([A-ZÁÉÍÓÚ][a-záéíóúñ]*)\b", low, text)
    return re.sub(r" {2,}", " ", text).strip()


def apply_fixes(text):
    text = tidy(text)  # las reglas se escriben sobre el texto ya ordenado (el que se lee al revisar)
    for pat, rep in fixes:
        text, n = pat.subn(rep, text)
        HITS[pat.pattern] = HITS.get(pat.pattern, 0) + n
    return tidy(text)


RES = {}
if RES_PATH and os.path.exists(RES_PATH):
    with open(RES_PATH, encoding="utf-8") as fh:
        RES = json.load(fh)

index, body, stats = [], [], []
files = sorted(glob.glob(os.path.join(JSON_DIR, "*.json")))
for i, path in enumerate(files, 1):
    with open(path, encoding="utf-8") as fh:
        d = json.load(fh)
    name = os.path.splitext(d["file"])[0]
    hot = {norm(h) for h in d.get("hotwords", "").split(",") if norm(h)}
    segs = [s for s in d["segments"] if not junk(s, d.get("prompt", ""), hot)]

    # agrupa en párrafos: corta en pausas largas o cuando el párrafo crece demasiado
    paras, cur, cur_start, last_end = [], [], None, 0
    for s in segs:
        txt = collapse(s["text"].strip())
        gap = s["start"] - last_end
        long_ = cur and (s["start"] - cur_start > 120 or sum(len(x) for x in cur) > 1400)
        ends_sentence = cur and re.search(r"[.?!]$", cur[-1])
        if cur and (gap > 4 or (long_ and ends_sentence) or s["start"] - cur_start > 200):
            paras.append((cur_start, " ".join(cur)))
            cur = []
        if not cur:
            cur_start = s["start"]
        if not cur or txt != cur[-1]:  # evita duplicar un segmento idéntico consecutivo
            cur.append(txt)
        last_end = s["end"]
    if cur:
        paras.append((cur_start, " ".join(cur)))

    stats.append((name, len(d["segments"]), len(d["segments"]) - len(segs)))
    hora = d.get("start_local", "?")
    tema, puntos = RES.get(name, ("", []))
    mins = max(1, round(d["duration"] / 60))
    index.append(f"- **Parte {i}** · {hora} h · {mins} min" + (f" — {tema}" if tema else ""))
    body += [f"## Parte {i}" + (f" — {tema}" if tema else ""), "",
             f"_{d['file']} · inicio {hora} h · duración {fmt(d['duration'])}_", ""]
    if puntos:
        body += ["### Resumen", ""] + [f"- {x}" for x in puntos] + ["", "### Transcripción", ""]
    if not paras:
        body += ["_(Sin habla audible.)_", ""]
    for t, p in paras:
        p = apply_fixes(collapse(p))
        if re.search(r"\w", p):  # una regla puede dejar vacío un párrafo
            body += [f"**[{fmt(t)}]** {p}", ""]

out = [f"# {TITLE}", "",
       f"_Transcripción automática de {len(files)} archivo(s) con Whisper. "
       "Las marcas [hh:mm:ss] indican el minuto dentro de cada archivo._",
       "", "## Índice", ""] + index + [""] + body
with open(OUT_MD, "w", encoding="utf-8") as fh:
    fh.write("\n".join(out))

for s in stats:
    print(*s)
sin_uso = [p.pattern for p, _ in fixes if HITS.get(p.pattern, 0) == 0]
if sin_uso:
    print(f"{len(sin_uso)} reglas sin coincidencia:")
    for p in sin_uso:
        print("   ", p)
