#!/usr/bin/env python3
"""Studio local — squelette HTTP (stdlib uniquement).

Routes :
  GET  /                     -> public/index.html
  GET  /api/health           -> disponibilité des outils (ffmpeg, ffprobe, node, Pillow, faster-whisper)
  GET  /api/skills           -> liste des skills présents dans ../.opencode/skills
  POST /api/upload           -> multipart/form-data (champ `audio` et/ou `music`) ou corps brut (?filename=&kind=)
  POST /api/transcribe       -> {upload_id, language?, music_upload_id?} : faster-whisper si dispo, sinon mode démo explicite
                                + alignement `voice-timeline-align` (segments/mots/silences/cues + références)
  POST /api/storyboard       -> {segments|text, duration_seconds?, skill?, audio_upload_id?, music_upload_id?}
                                storyboard conforme au schéma roblox-voxel-storytelling + alignement `voice-timeline-align`
  POST /api/render           -> {storyboard, audio_upload_id?, music_upload_id?} : rendu FFmpeg 1080x1920 + vérif ffprobe
  GET  /output/<fichier>     -> vidéos rendues

Contrat voix : les réponses de /api/transcribe et /api/storyboard embarquent `alignment` (schéma
voice-timeline-align 1.0.0), `alignment_validation` (sortie du validateur Node du skill) et
`alignment_status` (valid | invalid | unverified | incomplete). Les pistes source ne sont jamais
ouvertes en écriture : `voice_track.content_modified=false`, `music_track.processing="none"`,
`music_track.role="background"`. Si la voix ou la musique de référence manque, l'alignement est
explicitement `incomplete` (aucune durée ni timbre inventés) et le storyboard reste produit.

Aucun téléchargement automatique : si faster-whisper ou son modèle local ne sont pas disponibles,
la transcription bascule en mode démo explicite (`demo: true`).
"""
from __future__ import annotations

import hashlib
import json
import mimetypes
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import unicodedata
import uuid
from datetime import datetime, timezone
from email.parser import BytesParser
from email.policy import default as email_policy
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

ROOT = Path(__file__).resolve().parent
REPO = ROOT.parent
SKILLS_DIR = REPO / ".opencode" / "skills"
PUBLIC_DIR = ROOT / "public"
DATA_DIR = ROOT / "data"
UPLOAD_DIR = DATA_DIR / "uploads"
ALIGN_DIR = DATA_DIR / "alignments"
TMP_DIR = DATA_DIR / "tmp"
OUTPUT_DIR = ROOT / "output"
STORYBOARD_VALIDATOR = SKILLS_DIR / "roblox-voxel-storytelling" / "scripts" / "validate-storyboard.mjs"
VOICE_SKILL_DIR = SKILLS_DIR / "voice-timeline-align"
VOICE_ALIGNMENT_SCHEMA = VOICE_SKILL_DIR / "schemas" / "voice-alignment.schema.json"
VOICE_ALIGNMENT_VALIDATOR = VOICE_SKILL_DIR / "scripts" / "validate-voice-alignment.mjs"
VOICE_ALIGNMENT_CONTRACT = "voice-timeline-align@1.0.0"
MIN_SILENCE_SECONDS = 0.2
# --- intégration 3D (manifests + décalque de visage Blender headless, avec repli explicite)
ASSETS_DIR = ROOT / "assets"
CHARACTERS_MANIFEST = ASSETS_DIR / "characters_manifest.json"
FACES_MANIFEST = ASSETS_DIR / "faces_manifest.json"
SCENE_BINDINGS = ASSETS_DIR / "scene_bindings.json"
ASSETS_3D_VALIDATOR = ROOT / "scripts" / "validate-3d-assets.mjs"
BLENDER_FACE_SCRIPT = ROOT / "scripts" / "blender_apply_face.py"
BLENDER_CANDIDATES = ("/Applications/Blender.app/Contents/MacOS/Blender",)
BLENDER_RESULT_PREFIX = "STUDIO_BLENDER_RESULT "
RENDER_WIDTH, RENDER_HEIGHT = 1080, 1920

HOST = os.environ.get("STUDIO_HOST", "127.0.0.1")
PORT = int(os.environ.get("STUDIO_PORT", "8000"))
MAX_UPLOAD_BYTES = 250 * 1024 * 1024
ALLOWED_AUDIO_EXT = {".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac", ".opus", ".webm", ".mp4", ".mov"}
FFMPEG = os.environ.get("FFMPEG", "ffmpeg")
FFPROBE = os.environ.get("FFPROBE", "ffprobe")
NODE = os.environ.get("NODE", "node")
DEFAULT_SKILL = "roblox-voxel-storytelling"

for d in (UPLOAD_DIR, ALIGN_DIR, TMP_DIR, OUTPUT_DIR):
    d.mkdir(parents=True, exist_ok=True)

_RENDER_LOCK = threading.Lock()


# --------------------------------------------------------------------------- utils
def _tool(name: str) -> str | None:
    return shutil.which(name)


def _run(cmd: list[str], timeout: int = 120) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)


def _json_bytes(payload) -> bytes:
    return json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")


def _parse_frontmatter(text: str) -> dict:
    """Extraction minimale du frontmatter YAML (name, description, version)."""
    m = re.match(r"^---\s*\n(.*?)\n---\s*(?:\n|$)", text, re.S)
    if not m:
        return {}
    lines = m.group(1).splitlines()
    data: dict[str, str] = {}
    i = 0
    while i < len(lines):
        line = lines[i]
        fm = re.match(r"^([A-Za-z0-9_-]+):\s*(.*)$", line)
        if fm:
            key, val = fm.group(1), fm.group(2).strip()
            if val in (">", ">-", "|", "|-"):
                block: list[str] = []
                i += 1
                while i < len(lines) and (lines[i].startswith(" ") or lines[i].strip() == ""):
                    block.append(lines[i].strip())
                    i += 1
                joiner = " " if val.startswith(">") else "\n"
                data[key] = joiner.join(x for x in block if x).strip()
                continue
            data[key] = val.strip().strip('"').strip("'")
        i += 1
    return data


def _list_skills() -> list[dict]:
    skills = []
    if not SKILLS_DIR.is_dir():
        return skills
    for entry in sorted(SKILLS_DIR.iterdir()):
        skill_md = entry / "SKILL.md"
        if entry.is_dir() and skill_md.is_file():
            fm = _parse_frontmatter(skill_md.read_text(encoding="utf-8", errors="replace"))
            skills.append({
                "name": fm.get("name") or entry.name,
                "folder": entry.name,
                "description": fm.get("description", ""),
                "version": fm.get("version"),
                "path": str(entry.relative_to(REPO)),
                "files": sum(1 for p in entry.rglob("*") if p.is_file()),
            })
    return skills


def _find_upload(upload_id: str | None) -> Path | None:
    if not upload_id or not re.fullmatch(r"[a-f0-9]{12}", upload_id):
        return None
    matches = sorted(UPLOAD_DIR.glob(f"{upload_id}__*"))
    return matches[0] if matches else None


def _probe_duration(path: Path) -> float | None:
    if not _tool(FFPROBE):
        return None
    try:
        r = _run([FFPROBE, "-v", "error", "-show_entries", "format=duration", "-of", "json", str(path)], timeout=30)
        if r.returncode != 0:
            return None
        return round(float(json.loads(r.stdout)["format"]["duration"]), 3)
    except Exception:
        return None


def _timecode(total_ms: int) -> str:
    total_ms = max(0, int(round(total_ms)))
    minutes, rest = divmod(total_ms, 60_000)
    seconds, millis = divmod(rest, 1000)
    return f"{minutes:02d}:{seconds:02d}.{millis:03d}"


def _validate_storyboard(storyboard: dict) -> dict:
    if not _tool(NODE) or not STORYBOARD_VALIDATOR.is_file():
        return {"ran": False, "ok": None, "output": "node ou validateur introuvable — schéma non vérifié par script"}
    tmp = TMP_DIR / f"storyboard-{uuid.uuid4().hex[:8]}.json"
    tmp.write_text(json.dumps(storyboard, ensure_ascii=False, indent=2), encoding="utf-8")
    try:
        r = _run([NODE, str(STORYBOARD_VALIDATOR), str(tmp)], timeout=60)
        return {"ran": True, "ok": r.returncode == 0, "output": (r.stdout + r.stderr).strip()[:4000]}
    except Exception as exc:  # pragma: no cover
        return {"ran": True, "ok": False, "output": f"échec exécution validateur : {exc}"}
    finally:
        tmp.unlink(missing_ok=True)


# --------------------------------------------------------------------------- contrat voice-timeline-align
def _find_optional_upload(payload: dict, key: str) -> Path | None:
    uid = payload.get(key)
    if not uid:
        return None
    path = _find_upload(uid)
    if not path:
        raise ValueError(f"{key} introuvable")
    return path


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _align_ref(path: Path) -> str:
    """Chemin de la source relatif au dossier des alignements (résolu par le validateur avec --check-files)."""
    return Path(os.path.relpath(path, ALIGN_DIR)).as_posix()


def _tc_to_seconds(timecode: str) -> float:
    return round(int(timecode[:2]) * 60 + int(timecode[3:5]) + int(timecode[6:9]) / 1000.0, 3)


def _norm_text(text: str) -> str:
    """Même normalisation que le validateur : NFC + espaces + espace avant ponctuation retirée."""
    t = unicodedata.normalize("NFC", str(text))
    t = re.sub(r"\s+", " ", t).strip()
    return re.sub(r"\s+([,.;:!?])", r"\1", t)


def _place_words(tokens: list[str], candidate_words, start: float, end: float) -> tuple[list[dict], bool]:
    """Timestamps de mots : ceux fournis s'ils sont cohérents (faster-whisper), sinon répartition uniforme signalée."""
    n = len(tokens)
    if n == 0 or end <= start:
        return [], False
    cand: list[tuple[str, float, float]] = []
    if isinstance(candidate_words, list) and candidate_words:
        for w in candidate_words:
            if not isinstance(w, dict):
                cand = []
                break
            wt = str(w.get("text") or "").strip()
            try:
                ws, we = float(w.get("start_seconds")), float(w.get("end_seconds"))
            except (TypeError, ValueError):
                cand = []
                break
            if wt:
                cand.append((wt, ws, we))
    if cand and " ".join(c[0] for c in cand) == " ".join(tokens):
        placed: list[dict] = []
        prev_end = start
        ok = True
        for wt, ws, we in cand:
            ws = round(max(ws, prev_end, start), 3)
            we = round(min(we, end), 3)
            if we <= ws:
                ok = False
                break
            placed.append({"text": wt, "start_seconds": ws, "end_seconds": we})
            prev_end = we
        if ok and len(placed) == n:
            return placed, True
    # répartition uniforme (timestamps synthétiques) : mots contigus, jamais chevauchants, confinés à [start, end]
    if end - start < n * 0.001 - 1e-9:
        return [], False
    bounds = [round(start + (end - start) * k / n, 3) for k in range(n + 1)]
    bounds[0], bounds[-1] = round(start, 3), round(end, 3)
    placed = []
    for k, token in enumerate(tokens):
        if bounds[k + 1] <= bounds[k]:
            return [], False
        placed.append({"text": token, "start_seconds": bounds[k], "end_seconds": bounds[k + 1]})
    return placed, False


def _alignment_scenes_from_segments(segments: list[dict]) -> list[dict]:
    """Scènes d'alignement depuis les segments de transcription (champs visuels encore à définir)."""
    scenes = []
    for s in segments or []:
        try:
            start, end = round(float(s.get("start", 0.0)), 3), round(float(s.get("end", 0.0)), 3)
        except (TypeError, ValueError, AttributeError):
            continue
        text = str(s.get("text") or "").strip()
        if not text or end <= start:
            continue
        scenes.append({
            "start": start, "end": end, "text": text,
            "words": s.get("words") if isinstance(s.get("words"), list) else None,
            "visual_action": "À définir dans le storyboard (alignement voix seul).",
            "camera": "À définir (non fourni par voice-timeline-align).",
            "animation": "À définir (non fourni par voice-timeline-align).",
            "on_screen_text": [{
                "text": _wrap_words(text), "start_seconds": start, "end_seconds": end,
                "style": "sous-titre par défaut à valider dans le storyboard",
            }],
            "sfx": [],
        })
    return scenes


def _alignment_scenes_from_storyboard(storyboard: dict, words_by_text: dict[str, list]) -> list[dict]:
    """Scènes d'alignement calquées sur les scènes du storyboard (mêmes bornes temporelles)."""
    scenes = []
    for sc in storyboard.get("scenes") or []:
        start = _tc_to_seconds(sc.get("start", "00:00.000"))
        end = _tc_to_seconds(sc.get("end", "00:00.000"))
        text = str(sc.get("transcribed_text") or "").strip()
        if not text or end <= start:
            continue
        cam = sc.get("camera") or {}
        camera = f"{cam.get('framing', '?')} / {cam.get('angle', '?')} / {cam.get('movement', '?')}"
        anims = sc.get("animation") or []
        animation = "; ".join(
            f"{a.get('target', '?')} {a.get('effect', '?')} "
            f"({int(a.get('start_offset_ms', 0))}→{int(a.get('start_offset_ms', 0)) + int(a.get('duration_ms', 0))} ms)"
            for a in anims) or "aucune animation"
        texts = []
        for t in sc.get("on_screen_text") or []:
            content = str(t.get("content") or "").strip()
            if not content:
                continue
            ts = round(max(start, start + int(t.get("start_offset_ms", 0) or 0) / 1000.0), 3)
            te = round(min(end, ts + max(1, int(t.get("duration_ms", 0) or 0)) / 1000.0), 3)
            if te <= ts:
                continue
            texts.append({
                "text": content, "start_seconds": ts, "end_seconds": te,
                "style": f"{t.get('kind', 'text')} / {t.get('position', 'lower_third')} / {t.get('visual_style', 'default')}",
            })
        scenes.append({
            "start": start, "end": end, "text": text,
            "words": words_by_text.get(_norm_text(text)),
            "visual_action": str(sc.get("visual_action") or "").strip() or "Action visuelle à définir.",
            "camera": camera, "animation": animation, "on_screen_text": texts, "sfx": [],
        })
    return scenes


def _build_alignment(scenes: list[dict], *, video_duration: float, voice: Path | None, music: Path | None,
                     demo: bool = False, word_hint: str | None = None) -> tuple[dict | None, list[str], dict]:
    """Construit un document voice-timeline-align 1.0.0. Retourne (alignment | None, manques, méta)."""
    missing: list[str] = []
    voice_duration = _probe_duration(voice) if voice else None
    music_duration = _probe_duration(music) if music else None
    if voice is None:
        missing.append("voice_track : aucune piste vocale fournie (référence audio requise par le contrat)")
    elif voice_duration is None:
        missing.append("voice_track.duration_seconds : durée de la voix inconnue (ffprobe sans réponse) — durée non inventée")
    if music is None:
        missing.append("music_track : aucune musique de référence fournie (le contrat exige la référence ; aucune durée inventée)")
    elif music_duration is None:
        missing.append("music_track.duration_seconds : durée de la musique inconnue (ffprobe sans réponse) — durée non inventée")
    if missing:
        return None, missing, {"contract": VOICE_ALIGNMENT_CONTRACT, "demo": demo, "word_timestamps": None, "missing": missing}
    assert voice is not None and music is not None and voice_duration is not None and music_duration is not None

    video_duration = round(max(float(video_duration or 0.0), float(voice_duration)), 3)
    notes: list[str] = [word_hint] if word_hint else []
    skipped: list[str] = []
    dropped: list[str] = []
    segments: list[dict] = []
    words: list[dict] = []
    seg_word_ids: list[list[str]] = []
    used_real = used_synth = 0

    for sc in scenes:
        seg_start, seg_end = round(float(sc["start"]), 3), round(float(sc["end"]), 3)
        text = str(sc["text"]).strip()
        if not text or seg_end <= seg_start:
            continue
        if seg_start >= voice_duration - 1e-6:
            skipped.append(f"{seg_start:.3f}–{seg_end:.3f} s : après la fin de la voix ({voice_duration:.3f} s), aucun mot à aligner")
            continue
        seg_end = min(seg_end, video_duration)
        word_end_limit = round(min(seg_end, voice_duration), 3)
        tokens = text.split()
        placed, real = _place_words(tokens, sc.get("words"), seg_start, word_end_limit)
        if not placed:
            dropped.append(f"« {_wrap_words(text, 60)} » ({seg_start:.3f}–{word_end_limit:.3f} s) : impossible de placer des mots valides")
            continue
        seg_id = f"seg-{len(segments) + 1:03d}"
        word_ids: list[str] = []
        for w in placed:
            wid = f"w{len(words) + 1:03d}"
            words.append({"id": wid, "segment_id": seg_id, "start_seconds": w["start_seconds"],
                          "end_seconds": w["end_seconds"], "text": w["text"]})
            word_ids.append(wid)
        if real:
            used_real += 1
        else:
            used_synth += 1
        seg_word_ids.append(word_ids)
        segments.append({
            "id": seg_id, "start_seconds": seg_start, "end_seconds": seg_end,
            "transcript": " ".join(w["text"] for w in placed),
            "visual_action": str(sc.get("visual_action") or "").strip() or "Action visuelle à définir.",
            "camera": str(sc.get("camera") or "").strip() or "Cadrage à définir.",
            "animation": str(sc.get("animation") or "").strip() or "Animation à définir.",
            "on_screen_text": sc.get("on_screen_text") or [],
            "sfx": [],
        })

    if dropped or not segments:
        problems = dropped or ["aucune scène vocale exploitable pour l'alignement"]
        return None, problems, {"contract": VOICE_ALIGNMENT_CONTRACT, "demo": demo, "word_timestamps": None, "missing": problems}

    # silences : écarts entre mots consécutifs (jamais superposés à un mot)
    silences: list[dict] = []

    def add_silence(start: float, end: float, kind: str) -> None:
        start, end = round(start, 3), round(end, 3)
        if end - start + 1e-9 < MIN_SILENCE_SECONDS or end > video_duration + 1e-9 or start < 0 or end <= start:
            return
        silences.append({"id": f"sil-{len(silences) + 1:03d}", "start_seconds": start, "end_seconds": end, "kind": kind})

    add_silence(0.0, words[0]["start_seconds"], "leading")
    for a, b in zip(words, words[1:]):
        add_silence(a["end_seconds"], b["start_seconds"], "natural_pause")
    add_silence(words[-1]["end_seconds"], video_duration, "trailing")

    # cues : recommandations de changement de scène dérivées des bornes voix (jamais un rendu audio)
    cues = [{
        "id": f"cue-{i:03d}", "type": "scene_change",
        "start_seconds": segments[i]["start_seconds"], "end_seconds": segments[i]["end_seconds"],
        "label": f"Changement de scène vers {segments[i]['id']}", "intensity": 0.5,
        "word_ids": [seg_word_ids[i][0]],
    } for i in range(1, len(segments))]

    if used_real and used_synth:
        provenance = "mixte : timestamps de mots fournis (faster-whisper) + répartition uniforme pour les autres scènes"
    elif used_real:
        provenance = "timestamps de mots fournis (faster-whisper, word_timestamps)"
    else:
        provenance = "mots répartis uniformément dans chaque scène (timestamps synthétiques — aucun word_timestamps fourni)"

    alignment = {
        "schema_version": "1.0.0",
        "video_duration_seconds": video_duration,
        "voice_track": {
            "file": _align_ref(voice), "duration_seconds": round(voice_duration, 3),
            "sha256": _sha256_file(voice), "content_modified": False,
        },
        "music_track": {
            "file": _align_ref(music), "duration_seconds": round(music_duration, 3),
            "sha256": _sha256_file(music), "role": "background", "processing": "none",
        },
        "segments": segments,
        "words": words,
        "silences": silences,
        "cues": cues,
    }
    meta = {
        "contract": VOICE_ALIGNMENT_CONTRACT, "demo": demo, "word_timestamps": provenance,
        "voice_duration_seconds": round(voice_duration, 3), "music_duration_seconds": round(music_duration, 3),
        "video_duration_seconds": video_duration, "skipped_scenes": skipped,
        "notes": notes + [
            "voice_track.content_modified=false ; music_track.role=background, processing=none : "
            "références seules (hashes d'intégrité), aucune analyse ni altération des fichiers source.",
            "silences et cues sont des recommandations dérivées des timestamps voix ; aucun mix audio n'est revendiqué ici.",
        ],
    }
    return alignment, [], meta


def _validate_alignment_file(path: Path) -> dict:
    if not _tool(NODE) or not VOICE_ALIGNMENT_VALIDATOR.is_file():
        return {"ran": False, "ok": None, "output": "node ou validateur voice-timeline-align introuvable — contrat non vérifié par script"}
    try:
        r = _run([NODE, str(VOICE_ALIGNMENT_VALIDATOR), str(path), "--check-files"], timeout=60)
        return {
            "ran": True, "ok": r.returncode == 0, "returncode": r.returncode,
            "validator": str(VOICE_ALIGNMENT_VALIDATOR.relative_to(REPO)), "check_files": True,
            "output": (r.stdout + r.stderr).strip()[:4000],
        }
    except Exception as exc:  # pragma: no cover
        return {"ran": True, "ok": False, "output": f"échec exécution validateur : {exc}"}


def _produce_alignment(scenes: list[dict], *, video_duration: float, voice: Path | None, music: Path | None,
                       stem: str, demo: bool = False, word_hint: str | None = None) -> dict:
    """Construit, enregistre dans data/alignements/, valide via le script du skill, et renvoie le bloc de réponse."""
    alignment, missing, meta = _build_alignment(scenes, video_duration=video_duration, voice=voice, music=music,
                                                demo=demo, word_hint=word_hint)
    block = {
        "alignment_contract": VOICE_ALIGNMENT_CONTRACT, "alignment_status": "incomplete",
        "alignment": None, "alignment_validation": None, "alignment_path": None,
        "alignment_missing": missing, "alignment_meta": meta,
    }
    if alignment is None:
        return block
    safe = re.sub(r"[^A-Za-z0-9_-]+", "_", stem)[:60] or "alignement"
    path = ALIGN_DIR / f"alignment-{safe}.json"
    path.write_text(json.dumps(alignment, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    validation = _validate_alignment_file(path)
    ok = validation.get("ok")
    block.update({
        "alignment": alignment, "alignment_validation": validation, "alignment_missing": [],
        "alignment_path": path.relative_to(REPO).as_posix(),
        "alignment_status": "valid" if ok is True else ("unverified" if ok is None else "invalid"),
    })
    return block


# --------------------------------------------------------------------------- transcription
def _demo_transcription(duration: float, reason: str) -> dict:
    """Mode démo explicite : aucun contenu réel n'est inventé, texte neutre à remplacer."""
    duration = max(1.0, float(duration))
    count = 5 if duration >= 5 else max(1, int(round(duration)))
    step = duration / count
    segments = []
    for i in range(count):
        segments.append({
            "id": i,
            "start": round(i * step, 3),
            "end": round(duration if i == count - 1 else (i + 1) * step, 3),
            "text": f"[DÉMO {i + 1}/{count}] Narration factice à remplacer — transcription réelle indisponible.",
        })
    return {
        "mode": "demo",
        "demo": True,
        "message": f"Mode démo explicite : aucune transcription réelle effectuée ({reason}). "
                   "Le texte ci-dessous est un espace réservé à remplacer dans le tableau.",
        "duration_seconds": round(duration, 3),
        "language": None,
        "text": " ".join(s["text"] for s in segments),
        "segments": segments,
    }


def _transcribe(audio: Path, language: str | None) -> dict:
    duration = _probe_duration(audio) or 0.0
    try:
        from faster_whisper import WhisperModel  # type: ignore
    except Exception as exc:
        return _demo_transcription(duration or 15.0, f"faster-whisper indisponible : {exc.__class__.__name__}")

    model_path = os.environ.get("STUDIO_WHISPER_MODEL", "").strip()
    if not model_path:
        return _demo_transcription(duration or 15.0, "STUDIO_WHISPER_MODEL non défini (pas de téléchargement automatique)")
    if not Path(model_path).exists():
        return _demo_transcription(duration or 15.0, f"modèle local introuvable : {model_path}")
    try:
        model = WhisperModel(model_path, device=os.environ.get("STUDIO_WHISPER_DEVICE", "cpu"),
                             compute_type=os.environ.get("STUDIO_WHISPER_COMPUTE", "int8"),
                             local_files_only=True)
        # word_timestamps=True : nécessaires au contrat voice-timeline-align (mots horodatés, sans invention)
        seg_iter, info = model.transcribe(str(audio), language=language or None, vad_filter=True, word_timestamps=True)
        segments = []
        for s in seg_iter:
            text = (s.text or "").strip()
            if not text:
                continue
            words = []
            for w in list(getattr(s, "words", None) or []):
                wt = (getattr(w, "word", "") or "").strip()
                if not wt:
                    continue
                words.append({"text": wt, "start_seconds": round(float(w.start), 3), "end_seconds": round(float(w.end), 3)})
            if words:
                text = " ".join(w["text"] for w in words)
            segments.append({"id": len(segments), "start": round(float(s.start), 3), "end": round(float(s.end), 3),
                             "text": text, "words": words})
        if not segments:
            return _demo_transcription(duration or 15.0, "faster-whisper n'a produit aucun segment")
        return {
            "mode": "faster-whisper",
            "demo": False,
            "message": f"Transcription locale faster-whisper ({Path(model_path).name}).",
            "duration_seconds": duration or round(segments[-1]["end"], 3),
            "language": getattr(info, "language", language),
            "text": " ".join(s["text"] for s in segments),
            "segments": segments,
        }
    except Exception as exc:
        return _demo_transcription(duration or 15.0, f"échec faster-whisper : {exc}")


# --------------------------------------------------------------------------- storyboard
def _wrap_words(text: str, max_chars: int = 91) -> str:
    text = " ".join(text.split())
    return text if len(text) <= max_chars else text[: max_chars - 1].rstrip() + "…"


def _build_storyboard(payload: dict) -> dict:
    segments = payload.get("segments") or []
    full_text = (payload.get("text") or "").strip()
    duration = payload.get("duration_seconds")
    if not duration or float(duration) <= 0:
        if segments:
            duration = max(float(s.get("end", 0)) for s in segments)
        else:
            duration = 15.0
    duration = round(float(duration), 3)
    total_ms = int(round(duration * 1000))

    raw: list[tuple[int, int, str]] = []
    if segments:
        ordered = sorted(segments, key=lambda s: float(s.get("start", 0)))
        for s in ordered:
            text = (s.get("text") or "").strip()
            if not text:
                continue
            raw.append((int(round(float(s.get("start", 0)) * 1000)), int(round(float(s.get("end", 0)) * 1000)), text))
    if not raw:
        text = full_text or "[Narration à compléter]"
        parts = [p.strip() for p in re.split(r"(?<=[.!?…])\s+", text) if p.strip()] or [text]
        parts = parts[:8]
        step = duration / len(parts)
        raw = [(int(round(i * step * 1000)), int(round((i + 1) * step * 1000)), p) for i, p in enumerate(parts)]

    scenes = []
    cursor = 0
    for i, (start_ms, end_ms, text) in enumerate(raw):
        is_last = i == len(raw) - 1
        start_ms = cursor
        end_ms = total_ms if is_last else max(start_ms + 250, min(total_ms - 250 * (len(raw) - 1 - i), end_ms))
        if end_ms <= start_ms:
            continue
        cursor = end_ms
        scene_ms = end_ms - start_ms
        sub = _wrap_words(text)
        cameras = [("wide", "low_angle", "push_in"), ("medium", "eye_level", "push_in"), ("close_up", "low_angle", "static"),
                   ("medium", "high_angle", "pan_right"), ("medium", "low_angle", "pull_out")]
        framing, angle, movement = cameras[i % len(cameras)]
        scenes.append({
            "id": f"scene-{i + 1}",
            "start": _timecode(start_ms),
            "end": _timecode(end_ms),
            "transcribed_text": text,
            "visual_action": f"Plan {framing} sur l'avatar voxel récurrent ; illustrer : {sub}",
            "camera": {"framing": framing, "angle": angle, "movement": movement},
            "animation": [{"target": "avatar", "effect": "enter", "easing": "back_out",
                           "start_offset_ms": min(150, max(0, scene_ms - 300)), "duration_ms": min(600, max(1, scene_ms - 150))}],
            "on_screen_text": [{"content": sub, "kind": "subtitle", "position": "lower_third",
                                "visual_style": "white_black_stroke", "start_offset_ms": 0, "duration_ms": scene_ms}],
            "sfx": [],
        })
    if not scenes:
        scenes = [{
            "id": "scene-1", "start": "00:00.000", "end": _timecode(total_ms),
            "transcribed_text": full_text or "[Narration à compléter]",
            "visual_action": "Plan d'établissement sur l'univers voxel.", "camera": {"framing": "wide", "angle": "eye_level", "movement": "push_in"},
            "animation": [], "on_screen_text": [], "sfx": [],
        }]

    storyboard = {
        "version": "1.0",
        "style": {
            "name": payload.get("style_name") or "Roblox / Voxel storytelling rapide",
            "visual_language": "Univers 3D cubique coloré, avatar voxel expressif récurrent, éclairage nocturne contrasté.",
            "pacing": "Scènes contiguës alignées sur les segments de narration.",
            "caption_rules": "Sous-titres français synchronisés, gras blanc à contour noir au tiers inférieur.",
            "color_palette": ["bleu nuit", "jaune doré", "rouge alarme", "blanc cassé", "noir contour"],
            "recurring_motifs": ["avatar voxel récurrent", "couronne dorée"],
        },
        "video": {"width": 1080, "height": 1920, "fps": 30, "duration_seconds": duration},
        "scenes": scenes,
    }
    return storyboard


# --------------------------------------------------------------------------- intégration 3D (manifests)
def _blender_path() -> str | None:
    """Blender headless : STUDIO_BLENDER, emplacements usuels, puis PATH. Aucun téléchargement."""
    override = os.environ.get("STUDIO_BLENDER", "").strip()
    if override:
        return override if Path(override).is_file() else None
    for cand in BLENDER_CANDIDATES:
        if Path(cand).is_file():
            return cand
    return shutil.which("blender")


def _assets_3d_context() -> dict:
    """Recharge les manifests 3D (petits fichiers) : personnages, visages, liaisons de scènes, loader modulaire."""
    ctx: dict = {"characters": {}, "faces": {}, "bindings": {"default": None, "scenes": {}}, "asset_loader": {}, "errors": []}
    try:
        characters_doc = json.loads(CHARACTERS_MANIFEST.read_text(encoding="utf-8"))
        characters = characters_doc.get("characters") or []
        ctx["asset_loader"] = characters_doc.get("asset_loader") if isinstance(characters_doc.get("asset_loader"), dict) else {}
        faces = json.loads(FACES_MANIFEST.read_text(encoding="utf-8")).get("faces") or []
        bindings = json.loads(SCENE_BINDINGS.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        ctx["errors"].append(f"manifest 3D manquant : {exc.filename}")
        return ctx
    except Exception as exc:
        ctx["errors"].append(f"manifest 3D illisible : {exc}")
        return ctx
    for ch in characters:
        if isinstance(ch, dict) and isinstance(ch.get("id"), str):
            ctx["characters"][ch["id"]] = ch
    for face in faces:
        if isinstance(face, dict) and isinstance(face.get("id"), str):
            ctx["faces"][face["id"]] = face
    for ref in bindings.get("scenes") or []:
        if isinstance(ref, dict) and isinstance(ref.get("scene_id"), str):
            ctx["bindings"]["scenes"][ref["scene_id"]] = ref
    if isinstance(bindings.get("default"), dict):
        ctx["bindings"]["default"] = bindings["default"]
    return ctx


def _safe_asset(rel: object, root: Path) -> Path | None:
    """Chemin asset confiné sous assets/ (relatif au studio), sinon None."""
    if not isinstance(rel, str) or not rel or rel.startswith("/") or "\\" in rel:
        return None
    candidate = (ROOT / rel).resolve()
    try:
        candidate.relative_to(ASSETS_DIR.resolve())
    except ValueError:
        return None
    if not rel.startswith(root.name + "/") and not rel.startswith(f"assets/{root.name}/"):
        return None
    return candidate


CAMERA_PRESETS = ("wide", "medium", "close_up")
ANIMATIONS = ("idle_bounce", "nod", "shake", "zoom_in")
ASSET_EXTS = (".blend", ".glb")


def _character_asset_candidates(ch: dict, cid: str) -> list[dict]:
    """Candidats d'asset modulaire d'un personnage : champs `asset`, `glb`, `blend` puis chemins conventionnels."""
    out: list[dict] = []
    for field in ("asset", "glb", "blend"):
        rel = ch.get(field)
        if isinstance(rel, str) and rel:
            out.append({"field": field, "rel": rel})
    for ext in (".glb", ".blend"):
        out.append({"field": "convention", "rel": f"assets/characters/{cid}{ext}"})
    return out


def _asset_exists(rel: object) -> Path | None:
    """Chemin absolu d'un asset .blend/.glb existant sous assets/characters/, sinon None."""
    if not isinstance(rel, str) or not rel.lower().endswith(ASSET_EXTS) or rel.startswith("/") or "\\" in rel:
        return None
    path = _safe_asset(rel, ASSETS_DIR / "characters")
    if path is None or not path.is_file():
        return None
    return path


def _resolve_scene_3d(ctx: dict, scene_id: object) -> dict:
    """Résout character_id + face_id + profil (camera_preset, anim) et l'asset modulaire (.blend/.glb).

    Repli explicite : si l'asset du personnage est absent, utilise l'asset de repli déclaré
    (voxel_hero.blend) et le signale dans `asset_fallback`.
    """
    ref, source = None, None
    default_ref = ctx["bindings"].get("default") if isinstance(ctx["bindings"], dict) else None
    if isinstance(scene_id, str) and scene_id in ctx["bindings"]["scenes"]:
        ref, source = ctx["bindings"]["scenes"][scene_id], "scene"
    elif default_ref:
        ref, source = default_ref, "default"
    if not ref:
        return {"ok": False, "scene_id": scene_id, "reason": "aucune référence character_id/face_id (scene_bindings)"}
    cid, fid = ref.get("character_id"), ref.get("face_id")
    face = ctx["faces"].get(fid) if isinstance(fid, str) else None
    if face is None:
        return {"ok": False, "scene_id": scene_id, "character_id": cid, "face_id": fid,
                "reason": f"face_id inconnu dans faces_manifest : {fid}"}
    if face.get("mode") != "RGBA":
        return {"ok": False, "scene_id": scene_id, "character_id": cid, "face_id": fid,
                "reason": f"visage {fid} non RGBA (mode={face.get('mode')!r})"}
    face_png = _safe_asset(face.get("file"), ASSETS_DIR / "faces")
    if face_png is None or not face_png.is_file():
        return {"ok": False, "scene_id": scene_id, "character_id": cid, "face_id": fid,
                "reason": f"asset PNG manquant ou hors assets/faces : {face.get('file')}"}

    # profil de scène : champ de la liaison, sinon celui du bloc `default`, sinon défauts du script
    def _profile(key: str, allowed: tuple, fallback: str) -> tuple[str, str]:
        val = ref.get(key)
        origin = "scene" if val in allowed else None
        if origin is None and isinstance(default_ref, dict) and default_ref.get(key) in allowed:
            val, origin = default_ref.get(key), "default"
        if origin is None:
            return fallback, "default_script"
        return str(val), origin

    camera_preset, camera_src = _profile("camera_preset", CAMERA_PRESETS, "medium")
    anim, anim_src = _profile("anim", ANIMATIONS, "none")
    profile = {"camera_preset": camera_preset, "camera_preset_source": camera_src, "anim": anim, "anim_source": anim_src}

    # personnage + asset modulaire (.blend/.glb) avec repli explicite sur voxel_hero.blend
    ch = ctx["characters"].get(cid) if isinstance(cid, str) else None
    if ch is None:
        return {"ok": False, "scene_id": scene_id, "character_id": cid, "face_id": fid,
                "reason": f"character_id inconnu dans characters_manifest : {cid}", **profile}
    asset_path, asset_rel, asset_field = None, None, None
    tried: list[str] = []
    for cand in _character_asset_candidates(ch, str(cid)):
        if cand["rel"] not in tried:
            tried.append(cand["rel"])
        path = _asset_exists(cand["rel"])
        if path is not None:
            asset_path, asset_rel, asset_field = path, cand["rel"], cand["field"]
            break
    decal = ch.get("face_decal") if isinstance(ch.get("face_decal"), dict) else {}
    used_char_id, used_ch, asset_fallback = str(cid), ch, None
    if asset_path is None:
        loader = ctx.get("asset_loader") if isinstance(ctx.get("asset_loader"), dict) else {}
        fb_cid = str(loader.get("fallback_character_id") or "voxel_hero")
        fb_rel = loader.get("fallback_asset") or f"assets/characters/{fb_cid}.blend"
        fb_path = _asset_exists(fb_rel)
        fb_ch = ctx["characters"].get(fb_cid) if isinstance(ctx["characters"].get(fb_cid), dict) else None
        if fb_path is None and fb_ch is not None:
            for cand in _character_asset_candidates(fb_ch, fb_cid):
                p = _asset_exists(cand["rel"])
                if p is not None:
                    fb_path, fb_rel = p, cand["rel"]
                    break
        if fb_path is None:
            return {"ok": False, "scene_id": scene_id, "character_id": cid, "face_id": fid,
                    "reason": f"asset 3D absent pour {cid} (essayés : {', '.join(tried)}) et repli {fb_rel} indisponible",
                    **profile}
        asset_path, asset_rel, asset_field = fb_path, fb_rel, "fallback"
        asset_fallback = {
            "scene_id": scene_id, "requested_character_id": str(cid), "requested_assets_tried": tried,
            "used_character_id": fb_cid, "used_asset": fb_rel,
            "reason": f"asset 3D absent pour {cid} ({', '.join(tried)}) → repli explicite sur {fb_rel}",
        }
        used_char_id, used_ch = fb_cid, (fb_ch if fb_ch is not None else ch)

    used_decal = used_ch.get("face_decal") if isinstance(used_ch.get("face_decal"), dict) else decal
    try:
        contrast = float(used_decal.get("decal_contrast", 1.0))
    except (TypeError, ValueError):
        contrast = 1.0
    contrast = max(0.0, min(2.0, contrast))
    uv_mapping = used_decal.get("uv_mapping") if used_decal.get("uv_mapping") in ("fit", "stretch", "cover") else "fit"
    return {
        "ok": True, "scene_id": scene_id, "source": source,
        "character_id": cid, "face_id": fid,
        "asset_character_id": used_char_id,
        "asset": asset_path, "asset_rel": asset_rel, "asset_field": asset_field,
        "asset_format": asset_path.suffix.lstrip(".").lower(),
        "asset_fallback": asset_fallback,
        "blend": asset_path, "face": face_png,
        "decal_object": str(used_decal.get("object") or "FACE_DECAL"),
        "uv_mapping": uv_mapping, "decal_contrast": contrast,
        **profile,
        "rel": {"blend": asset_rel, "face": face.get("file")},
    }


def _run_blender_face(blender: str, resolved: dict, out_png: Path) -> dict:
    """Lance scripts/blender_apply_face.py en headless pour une scène. Ne lève jamais : repli explicite."""
    samples = os.environ.get("STUDIO_BLENDER_SAMPLES", "16")
    timeout = int(os.environ.get("STUDIO_BLENDER_TIMEOUT", "240"))
    cmd = [
        blender, "-b", "--factory-startup", "--python-exit-code", "3", "--python", str(BLENDER_FACE_SCRIPT), "--",
        "--blend", str(resolved["blend"]), "--face", str(resolved["face"]), "--out", str(out_png),
        "--character", str(resolved["character_id"]), "--face-id", str(resolved["face_id"]),
        "--uv-mapping", str(resolved["uv_mapping"]), "--decal-contrast", str(resolved["decal_contrast"]),
        "--decal-object", str(resolved["decal_object"]),
        "--camera-preset", str(resolved.get("camera_preset") or "medium"),
        "--anim", str(resolved.get("anim") or "none"),
        "--width", str(RENDER_WIDTH), "--height", str(RENDER_HEIGHT),
        "--samples", str(samples),
    ]
    attempt = {"scene_id": resolved.get("scene_id"), "character_id": resolved["character_id"],
               "asset_character_id": resolved.get("asset_character_id", resolved["character_id"]),
               "asset_format": resolved.get("asset_format"), "asset": resolved.get("asset_rel"),
               "asset_fallback": resolved.get("asset_fallback"),
               "face_id": resolved["face_id"], "uv_mapping": resolved["uv_mapping"],
               "decal_contrast": resolved["decal_contrast"],
               "camera_preset": resolved.get("camera_preset"), "anim": resolved.get("anim")}
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return {"ok": False, "fallback": True, "reason": f"délai Blender dépassé ({timeout} s)", "attempt": attempt}
    except Exception as exc:
        return {"ok": False, "fallback": True, "reason": f"lancement Blender impossible : {exc}", "attempt": attempt}
    payload = None
    for line in (r.stdout or "").splitlines():
        if line.startswith(BLENDER_RESULT_PREFIX):
            try:
                payload = json.loads(line[len(BLENDER_RESULT_PREFIX):])
            except Exception:
                payload = None
    if payload is None:
        tail = ((r.stderr or "") + "\n" + (r.stdout or "")).strip()[-400:]
        reason = f"sortie Blender sans résultat JSON (rc={r.returncode})"
        if tail:
            reason += f" : {tail}"
        return {"ok": False, "fallback": True, "reason": reason, "attempt": attempt, "returncode": r.returncode}
    ok = bool(payload.get("ok")) and r.returncode == 0 and out_png.is_file() and out_png.stat().st_size > 0
    payload.setdefault("scene_id", resolved.get("scene_id"))
    payload["attempt"] = attempt
    payload["returncode"] = r.returncode
    payload["ok"] = ok
    payload["fallback"] = not ok
    if not ok and not payload.get("reason"):
        payload["reason"] = f"échec Blender (rc={r.returncode})"
    return payload


def _validate_assets_3d(storyboard: dict | None = None) -> dict:
    """Exécute scripts/validate-3d-assets.mjs (manifests + scènes du storyboard) et résume le résultat."""
    if not _tool(NODE) or not ASSETS_3D_VALIDATOR.is_file():
        return {"ran": False, "ok": None, "output": "node ou validateur 3D introuvable — manifests non vérifiés par script"}
    tmp = None
    cmd = [NODE, str(ASSETS_3D_VALIDATOR), "--json"]
    if storyboard is not None:
        tmp = TMP_DIR / f"assets3d-{uuid.uuid4().hex[:8]}.json"
        tmp.write_text(json.dumps(storyboard, ensure_ascii=False), encoding="utf-8")
        cmd += ["--storyboard", str(tmp)]
    try:
        r = _run(cmd, timeout=60)
        summary = None
        try:
            summary = json.loads(r.stdout)
        except Exception:
            summary = None
        out = {"ran": True, "ok": r.returncode == 0}
        if summary:
            out.update({
                "counts": summary.get("counts"), "errors": summary.get("errors") or [],
                "warnings": summary.get("warnings") or [], "resolved": summary.get("resolved") or [],
            })
        else:
            out["output"] = ((r.stdout or "") + (r.stderr or "")).strip()[:2000]
        return out
    except Exception as exc:  # pragma: no cover
        return {"ran": True, "ok": False, "output": f"échec exécution validateur 3D : {exc}"}
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)


# --------------------------------------------------------------------------- render
def _ffmpeg_path() -> str:
    p = os.environ.get("FFMPEG") or shutil.which("ffmpeg")
    if not p:
        raise RuntimeError("ffmpeg introuvable (installez-le ou définissez FFMPEG)")
    return p


def _ffprobe_path() -> str:
    p = os.environ.get("FFPROBE") or shutil.which("ffprobe")
    if not p:
        raise RuntimeError("ffprobe introuvable (installez-le ou définissez FFPROBE)")
    return p


def _load_fonts():
    from PIL import ImageFont  # type: ignore
    candidates_bold = [
        os.environ.get("STUDIO_FONT_BOLD", ""),
        "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
        "/Library/Fonts/Arial Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    ]
    candidates_regular = [
        os.environ.get("STUDIO_FONT_REGULAR", ""),
        "/System/Library/Fonts/Supplemental/Arial.ttf",
        "/Library/Fonts/Arial.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ]

    def pick(cands, size):
        for c in cands:
            if c and Path(c).is_file():
                try:
                    return ImageFont.truetype(c, size)
                except Exception:
                    continue
        return ImageFont.load_default()

    return pick(candidates_bold, 72), pick(candidates_bold, 48), pick(candidates_regular, 40)


def _wrap_px(draw, text: str, font, max_width: int) -> list[str]:
    words = text.split()
    lines: list[str] = []
    cur = ""
    for w in words:
        trial = (cur + " " + w).strip()
        if draw.textlength(trial, font=font) <= max_width or not cur:
            cur = trial
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines or [""]


def _scene_palette(i: int):
    return [(14, 26, 62), (22, 40, 92), (34, 24, 72), (16, 46, 70), (44, 28, 60), (18, 36, 56)][i % 6]


def _render_scene_png(scene: dict, index: int, count: int, out_png: Path, duration_s: float) -> None:
    from PIL import Image, ImageDraw  # type: ignore

    W, H = 1080, 1920
    bg = _scene_palette(index)
    accent = (255, 204, 0)
    img = Image.new("RGB", (W, H), bg)
    d = ImageDraw.Draw(img)
    # décor voxel simple : blocs décoratifs
    for k in range(6):
        x = 60 + ((k * 197 + index * 83) % 760)
        y = 420 + ((k * 311 + index * 137) % 980)
        shade = tuple(min(255, c + 18 + 6 * k) for c in bg)
        d.rounded_rectangle([x, y, x + 180, y + 180], radius=18, fill=shade)
    f_title, f_h2, f_body = _load_fonts()
    margin = 76

    pill = f"SCÈNE {index + 1}/{count}   {scene.get('start', '')} → {scene.get('end', '')}"
    pw = int(d.textlength(pill, font=f_h2)) + 64
    d.rounded_rectangle([margin, 120, margin + pw, 120 + 92], radius=46, fill=accent)
    d.text((margin + 32, 120 + 22), pill, font=f_h2, fill=(10, 10, 10))

    y = 280
    for line in _wrap_px(d, scene.get("id", f"scene-{index + 1}"), f_title, W - 2 * margin)[:2]:
        d.text((margin, y), line, font=f_title, fill=(255, 255, 255)); y += 86
    y += 24

    cam = scene.get("camera") or {}
    cam_line = f"Caméra : {cam.get('framing', '?')} / {cam.get('angle', '?')} / {cam.get('movement', '?')}"
    d.text((margin, y), cam_line, font=f_body, fill=(160, 220, 255)); y += 70

    d.text((margin, y), "Action visuelle", font=f_h2, fill=accent); y += 70
    for line in _wrap_px(d, scene.get("visual_action", ""), f_body, W - 2 * margin)[:9]:
        d.text((margin, y), line, font=f_body, fill=(240, 244, 255)); y += 58
    y += 30

    anims = scene.get("animation") or []
    if anims:
        d.text((margin, y), "Animations", font=f_h2, fill=accent); y += 66
        for a in anims[:5]:
            txt = f"• {a.get('target', '?')} : {a.get('effect', '?')} ({a.get('start_offset_ms', 0)}→{a.get('start_offset_ms', 0) + a.get('duration_ms', 0)} ms)"
            for line in _wrap_px(d, txt, f_body, W - 2 * margin)[:2]:
                d.text((margin, y), line, font=f_body, fill=(220, 228, 250)); y += 54
            y += 4
        y += 20

    texts = scene.get("on_screen_text") or []
    if texts:
        d.text((margin, y), "Textes écran", font=f_h2, fill=accent); y += 66
        for t in texts[:4]:
            txt = f"[{t.get('kind', '?')} / {t.get('position', '?')}] {t.get('content', '')}"
            for line in _wrap_px(d, txt, f_body, W - 2 * margin)[:2]:
                d.text((margin, y), line, font=f_body, fill=(255, 255, 255)); y += 54
            y += 4

    sfx = scene.get("sfx") or []
    if sfx:
        d.text((margin, y), "SFX", font=f_h2, fill=accent); y += 66
        for s in sfx[:5]:
            txt = f"• {s.get('name', '?')} @ {s.get('start_offset_ms', 0)} ms — {s.get('trigger', '')} ({s.get('volume_db', 0)} dB)"
            for line in _wrap_px(d, txt, f_body, W - 2 * margin)[:2]:
                d.text((margin, y), line, font=f_body, fill=(220, 228, 250)); y += 54
            y += 4

    # sous-titre en bas (zone sûre)
    sub = next((t.get("content", "") for t in texts if t.get("kind") == "subtitle"), None) or scene.get("transcribed_text", "")
    lines = _wrap_px(d, sub, f_h2, W - 2 * margin - 40)[:4]
    box_h = 40 + len(lines) * 62
    top = H - 180 - box_h
    d.rounded_rectangle([margin, top, W - margin, top + box_h], radius=28, fill=(0, 0, 0))
    ty = top + 22
    for line in lines:
        lw = d.textlength(line, font=f_h2)
        d.text(((W - lw) / 2, ty), line, font=f_h2, fill=(255, 255, 255)); ty += 62

    d.text((margin, H - 96), "Studio local — rendu de démonstration", font=f_body, fill=(170, 180, 210))
    img.save(out_png, "PNG")


def _render_video(storyboard: dict, audio: Path | None, music: Path | None, use_3d: bool = True,
                  music_ducking: bool = True) -> dict:
    ffmpeg = _ffmpeg_path()
    ffprobe = _ffprobe_path()
    video = storyboard["video"]
    duration = float(video["duration_seconds"])
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:6]
    out_file = OUTPUT_DIR / f"render-{stamp}.mp4"
    work = TMP_DIR / f"render-{stamp}"
    work.mkdir(parents=True, exist_ok=True)
    scenes = storyboard["scenes"]
    n = len(scenes)

    try:
        use_pil = False
        try:
            import PIL  # noqa: F401  # type: ignore
            use_pil = True
        except Exception:
            use_pil = False

        # --- 3D : décalque de visage Blender par scène ; sinon REPLI EXPLICITE vers le rendu actuel
        blender = _blender_path() if use_3d else None
        if use_3d:
            ctx = _assets_3d_context()
        else:
            ctx = {"errors": [], "characters": {}, "faces": {}, "bindings": {"default": None, "scenes": {}}, "asset_loader": {}}
        counts = {"blender": 0, "pillow": 0, "lavfi": 0}
        fallback_scenes: list[dict] = []
        asset_fallbacks: list[dict] = []
        attempts: list[dict] = []

        cmd: list[str] = [ffmpeg, "-y", "-hide_banner", "-loglevel", "error"]
        for i, scene in enumerate(scenes):
            start_s = int(scene["start"][:2]) * 60 + int(scene["start"][3:5]) + int(scene["start"][6:9]) / 1000
            end_s = int(scene["end"][:2]) * 60 + int(scene["end"][3:5]) + int(scene["end"][6:9]) / 1000
            seg_dur = max(0.05, end_s - start_s)
            scene_id = scene.get("id", f"scene-{i + 1}")
            png = work / f"scene-{i:02d}.png"
            rendered_3d = False
            reason = None
            if use_3d:
                resolved = _resolve_scene_3d(ctx, scene_id)
                if not resolved.get("ok"):
                    reason = str(resolved.get("reason") or "référence 3D non résolue")
                    if ctx.get("errors"):
                        reason += f" ({'; '.join(ctx['errors'])})"
                elif not blender:
                    reason = "Blender introuvable (STUDIO_BLENDER, /Applications/Blender.app ou PATH)"
                else:
                    res = _run_blender_face(blender, resolved, png)
                    tried = {**res.get("attempt", {}), **{k: v for k, v in res.items() if v is not None}}
                    tried.pop("attempt", None)
                    attempts.append({k: tried.get(k) for k in (
                        "scene_id", "character_id", "asset_character_id", "asset", "asset_format", "face_id",
                        "ok", "fallback", "reason", "engine", "blender_version",
                        "uv_mapping", "decal_contrast", "bright_contrast_input", "uv_scale", "uv_offset",
                        "camera", "camera_created", "camera_lens", "camera_location",
                        "camera_preset", "anim", "anim_applied", "anim_frame", "anim_keyframes", "animated",
                        "gltf_added_lighting", "returncode")})
                    if res.get("ok"):
                        rendered_3d = True
                        counts["blender"] += 1
                        if resolved.get("asset_fallback"):
                            asset_fallbacks.append(dict(resolved["asset_fallback"]))
                    else:
                        reason = str(res.get("reason") or f"échec Blender (rc={res.get('returncode')})")
                if not rendered_3d:
                    fallback_scenes.append({"scene_id": scene_id, "reason": reason or "échec 3D inconnu"})
            if rendered_3d or use_pil:
                if not rendered_3d:
                    _render_scene_png(scene, i, len(scenes), png, seg_dur)
                    counts["pillow"] += 1
                cmd += ["-loop", "1", "-framerate", "30", "-t", f"{seg_dur:.3f}", "-i", str(png)]
            else:
                color = "0x%02x%02x%02x" % _scene_palette(i)
                counts["lavfi"] += 1
                cmd += ["-f", "lavfi", "-t", f"{seg_dur:.3f}", "-i", f"color=c={color}:s=1080x1920:r=30"]

        renderer_parts = []
        if counts["blender"]:
            renderer_parts.append(f"Blender 3D ({counts['blender']}/{n} scènes)")
        if counts["pillow"]:
            renderer_parts.append(f"Pillow{' (repli 3D)' if use_3d else ''} ({counts['pillow']}/{n} scènes)")
        if counts["lavfi"]:
            renderer_parts.append(f"ffmpeg lavfi ({counts['lavfi']}/{n} scènes)")
        renderer = "ffmpeg+" + " + ".join(renderer_parts)
        fallback_reason = "; ".join(dict.fromkeys(f["reason"] for f in fallback_scenes))[:600] or None

        audio_inputs: list[tuple[int, float]] = []
        if audio:
            cmd += ["-i", str(audio)]
            audio_inputs.append((n, 1.0))
        if music:
            cmd += ["-i", str(music)]
            audio_inputs.append((n + len(audio_inputs), 0.2 if audio else 0.6))
        cmd_inputs = list(cmd)  # entrées (vidéo + audio) ; le filtre et les options de sortie sont ajoutés par tentative

        # --- mix final : voix + musique ; ducking optionnel de la musique sous la voix (sidechaincompress).
        #     Le ducking n'agit que dans le fichier de sortie : les pistes source ne sont jamais réécrites.
        DUCK_PARAMS = {"threshold": 0.03, "ratio": 8, "attack": 15, "release": 350, "makeup": 1, "level_sc": 1}
        has_voice, has_music = audio is not None, music is not None
        duck_requested = bool(music_ducking) and has_voice and has_music

        def _audio_filter(duck: bool) -> str:
            if len(audio_inputs) == 1:
                idx, vol = audio_inputs[0]
                return f";[{idx}:a]aresample=48000,volume={vol},apad[a]"
            if len(audio_inputs) == 2:
                (vi, vv), (mi, mv) = audio_inputs  # voix d'abord, musique ensuite (cf. construction des entrées)
                if duck:
                    return (
                        f";[{vi}:a]aresample=48000,volume={vv},asplit=2[voice][duckkey]"
                        f";[{mi}:a]aresample=48000,volume={mv}[musicbed]"
                        f";[musicbed][duckkey]sidechaincompress=threshold={DUCK_PARAMS['threshold']}:ratio={DUCK_PARAMS['ratio']}"
                        f":attack={DUCK_PARAMS['attack']}:release={DUCK_PARAMS['release']}:makeup={DUCK_PARAMS['makeup']}"
                        f":level_sc={DUCK_PARAMS['level_sc']}[ducked]"
                        f";[voice][ducked]amix=inputs=2:duration=longest:dropout_transition=0,apad[a]"
                    )
                return (
                    f";[{vi}:a]aresample=48000,volume={vv}[a0]"
                    f";[{mi}:a]aresample=48000,volume={mv}[a1]"
                    f";[a0][a1]amix=inputs=2:duration=longest:dropout_transition=0,apad[a]"
                )
            return ""

        def _ffmpeg_cmd(duck: bool) -> list[str]:
            fc = "".join(f"[{i}:v]" for i in range(n)) + f"concat=n={n}:v=1:a=0,fps=30,format=yuv420p[v]" + _audio_filter(duck)
            full = cmd_inputs + ["-filter_complex", fc, "-map", "[v]"]
            if audio_inputs:
                full += ["-map", "[a]"]
            full += ["-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-pix_fmt", "yuv420p", "-r", "30",
                     "-t", f"{duration:.3f}"]
            full += ["-c:a", "aac", "-b:a", "192k", "-ar", "48000"] if audio_inputs else ["-an"]
            full += ["-movflags", "+faststart", str(out_file)]
            return full

        duck_attempts = [True, False] if duck_requested else [False]
        duck_applied = False
        duck_fallback_reason = None
        last_err = None
        for k, want_duck in enumerate(duck_attempts):
            r = _run(_ffmpeg_cmd(want_duck), timeout=900)
            if r.returncode == 0 and out_file.is_file():
                duck_applied = bool(want_duck and duck_requested)
                break
            last_err = r
            if k + 1 < len(duck_attempts):
                duck_fallback_reason = (f"ducking sidechaincompress en échec (rc={r.returncode}) : "
                                        f"{(r.stderr or '')[-300:]}")[:500]
                try:
                    out_file.unlink(missing_ok=True)
                except Exception:
                    pass
        if last_err is not None and not duck_applied and (r.returncode != 0 or not out_file.is_file()):
            raise RuntimeError(f"ffmpeg a échoué (rc={r.returncode}) : {(r.stderr or '')[-1500:]}")

        duck_detail = None
        if not duck_requested:
            if not music_ducking:
                duck_detail = "ducking désactivé (music_ducking=false)"
            elif not has_music:
                duck_detail = "aucune musique fournie"
            elif not has_voice:
                duck_detail = "aucune voix fournie (ducking sans objet)"
        audio_mix = {
            "voice": has_voice, "music": has_music,
            "voice_volume": 1.0 if has_voice else None,
            "music_volume": ((0.2 if has_voice else 0.6) if has_music else None),
            "ducking": {
                "requested": bool(music_ducking), "applicable": bool(has_voice and has_music),
                "applied": bool(duck_applied),
                "filter": "sidechaincompress" if duck_applied else None,
                "params": DUCK_PARAMS if duck_applied else None,
                "detail": duck_detail,
                "fallback_reason": duck_fallback_reason,
            },
            "output_only": True,
            "sources_modified": False,
        }

        p = _run([ffprobe, "-v", "error", "-show_streams", "-show_format", "-of", "json", str(out_file)], timeout=60)
        if p.returncode != 0:
            raise RuntimeError(f"ffprobe a échoué : {p.stderr[-500:]}")
        probe = json.loads(p.stdout)
        streams = probe.get("streams", [])
        vstream = next((s for s in streams if s.get("codec_type") == "video"), None)
        astream = next((s for s in streams if s.get("codec_type") == "audio"), None)
        width = int(vstream.get("width", 0)) if vstream else 0
        height = int(vstream.get("height", 0)) if vstream else 0
        out_duration = float(probe.get("format", {}).get("duration", 0.0) or 0.0)
        checks = {
            "video_present": vstream is not None,
            "width_1080": width == 1080,
            "height_1920": height == 1920,
            "codec_h264": bool(vstream and vstream.get("codec_name") == "h264"),
            "duration_ok": abs(out_duration - duration) <= 0.25,
            "pixel_format_yuv420p": bool(vstream and vstream.get("pix_fmt") == "yuv420p"),
        }
        summary = {
            "width": width, "height": height,
            "fps": vstream.get("avg_frame_rate") if vstream else None,
            "video_codec": vstream.get("codec_name") if vstream else None,
            "pix_fmt": vstream.get("pix_fmt") if vstream else None,
            "audio_codec": astream.get("codec_name") if astream else None,
            "duration_seconds": round(out_duration, 3),
            "expected_duration_seconds": duration,
            "size_bytes": out_file.stat().st_size,
        }
        ok = all(checks.values())
        return {
            "ok": ok,
            "output_url": f"/output/{out_file.name}",
            "output_file": str(out_file),
            "probe": summary,
            "checks": checks,
            "renderer": renderer,
            "blender_3d": {
                "requested": bool(use_3d),
                "blender": blender,
                "script": str(BLENDER_FACE_SCRIPT.relative_to(ROOT)) if BLENDER_FACE_SCRIPT.is_file() else None,
                "scenes_total": n,
                "scenes_3d": counts["blender"],
                "scenes_fallback": len(fallback_scenes),
                "fallback_reason": fallback_reason,
                "fallback_scenes": fallback_scenes,
                "scenes_fallback_asset": len(asset_fallbacks),
                "asset_fallbacks": asset_fallbacks,
                "attempts": attempts,
            },
            "audio_mix": audio_mix,
            "rendered_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }
    finally:
        shutil.rmtree(work, ignore_errors=True)


# --------------------------------------------------------------------------- HTTP handler
class Handler(BaseHTTPRequestHandler):
    server_version = "LocalStudio/0.1"

    def log_message(self, fmt, *args):  # journal compact
        sys.stderr.write("[studio] %s - %s\n" % (self.address_string(), fmt % args))

    def _send(self, status: int, body: bytes, ctype: str = "application/json; charset=utf-8", extra: dict | None = None):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, status: int, payload):
        self._send(status, _json_bytes(payload))

    def _error(self, status: int, message: str, **extra):
        self._json(status, {"error": message, **extra})

    def _read_body(self, limit: int = MAX_UPLOAD_BYTES) -> bytes:
        length = int(self.headers.get("Content-Length") or 0)
        if length > limit:
            raise ValueError(f"corps trop volumineux ({length} octets > {limit})")
        return self.rfile.read(length) if length else b""

    def _read_json(self) -> dict:
        raw = self._read_body(limit=20 * 1024 * 1024)
        try:
            data = json.loads(raw.decode("utf-8") or "{}")
        except Exception as exc:
            raise ValueError(f"JSON invalide : {exc}")
        if not isinstance(data, dict):
            raise ValueError("le corps JSON doit être un objet")
        return data

    # ---- GET
    def do_GET(self):
        parsed = urlparse(self.path)
        path = unquote(parsed.path)
        if path in ("/", "/index.html"):
            f = PUBLIC_DIR / "index.html"
            if not f.is_file():
                return self._error(404, "public/index.html introuvable")
            return self._send(200, f.read_bytes(), "text/html; charset=utf-8")
        if path == "/api/skills":
            skills = _list_skills()
            return self._json(200, {"count": len(skills), "skills": skills, "default": DEFAULT_SKILL})
        if path == "/api/health":
            faster = False
            try:
                import faster_whisper  # noqa: F401  # type: ignore
                faster = True
            except Exception:
                faster = False
            pillow = False
            try:
                import PIL  # noqa: F401  # type: ignore
                pillow = True
            except Exception:
                pillow = False
            return self._json(200, {
                "ok": True,
                "tools": {
                    "ffmpeg": _tool("ffmpeg"),
                    "ffprobe": _tool("ffprobe"),
                    "node": _tool("node"),
                    "python3": sys.version.split()[0],
                    "pillow": pillow,
                    "faster_whisper": faster,
                    "whisper_model_env": bool(os.environ.get("STUDIO_WHISPER_MODEL", "").strip()),
                    "storyboard_validator": STORYBOARD_VALIDATOR.is_file(),
                    "voice_alignment_validator": VOICE_ALIGNMENT_VALIDATOR.is_file(),
                    "voice_alignment_schema": VOICE_ALIGNMENT_SCHEMA.is_file(),
                    "assets_3d_validator": ASSETS_3D_VALIDATOR.is_file(),
                    "blender_face_script": BLENDER_FACE_SCRIPT.is_file(),
                },
                "blender": _blender_path(),
                "blender_3d": {
                    "available": bool(_blender_path()) and BLENDER_FACE_SCRIPT.is_file(),
                    "characters_manifest": CHARACTERS_MANIFEST.is_file(),
                    "faces_manifest": FACES_MANIFEST.is_file(),
                    "scene_bindings": SCENE_BINDINGS.is_file(),
                    "samples": os.environ.get("STUDIO_BLENDER_SAMPLES", "16"),
                },
                "audio_mix": {"music_ducking_default": True, "music_ducking_filter": "sidechaincompress"},
                "voice_alignment_contract": VOICE_ALIGNMENT_CONTRACT,
                "mode_transcription": "faster-whisper" if (faster and os.environ.get("STUDIO_WHISPER_MODEL", "").strip()) else "demo",
            })
        if path.startswith("/output/"):
            name = Path(path).name
            f = OUTPUT_DIR / name
            if not re.fullmatch(r"[A-Za-z0-9._-]+", name) or not f.is_file():
                return self._error(404, "fichier de sortie introuvable")
            ctype = mimetypes.guess_type(name)[0] or "application/octet-stream"
            size = f.stat().st_size
            rng = self.headers.get("Range")
            if rng and rng.startswith("bytes="):
                a, _, b = rng[6:].partition("-")
                start = int(a) if a else 0
                end = int(b) if b else size - 1
                start, end = max(0, start), min(size - 1, end)
                chunk = f.read_bytes()[start:end + 1]
                self.send_response(206)
                self.send_header("Content-Type", ctype)
                self.send_header("Accept-Ranges", "bytes")
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
                self.send_header("Content-Length", str(len(chunk)))
                self.end_headers()
                self.wfile.write(chunk)
                return
            return self._send(200, f.read_bytes(), ctype, {"Accept-Ranges": "bytes"})
        return self._error(404, f"route inconnue : {path}")

    # ---- POST
    def do_POST(self):
        parsed = urlparse(self.path)
        path = unquote(parsed.path)
        try:
            if path == "/api/upload":
                return self._handle_upload(parsed)
            if path == "/api/transcribe":
                return self._handle_transcribe()
            if path == "/api/storyboard":
                return self._handle_storyboard()
            if path == "/api/render":
                return self._handle_render()
            return self._error(404, f"route inconnue : {path}")
        except ValueError as exc:
            return self._error(400, str(exc))
        except subprocess.TimeoutExpired as exc:
            return self._error(504, f"délai dépassé : {exc}")
        except Exception as exc:  # filet de sécurité : erreur JSON explicite
            return self._error(500, f"{exc.__class__.__name__}: {exc}")

    def _save_upload(self, kind: str, filename: str, data: bytes) -> dict:
        ext = Path(filename or "").suffix.lower()
        if ext not in ALLOWED_AUDIO_EXT:
            raise ValueError(f"extension audio non autorisée : {ext or '(vide)'} (autorisées : {', '.join(sorted(ALLOWED_AUDIO_EXT))})")
        if not data:
            raise ValueError("fichier vide")
        upload_id = uuid.uuid4().hex[:12]
        safe_stem = re.sub(r"[^A-Za-z0-9._-]+", "_", Path(filename).stem)[:60] or "audio"
        dest = UPLOAD_DIR / f"{upload_id}__{kind}__{safe_stem}{ext}"
        dest.write_bytes(data)
        return {
            "upload_id": upload_id,
            "kind": kind,
            "filename": filename,
            "size_bytes": len(data),
            "duration_seconds": _probe_duration(dest),
        }

    def _handle_upload(self, parsed):
        ctype = self.headers.get("Content-Type", "")
        body = self._read_body()
        saved: list[dict] = []
        if ctype.startswith("multipart/form-data"):
            try:
                msg = BytesParser(policy=email_policy).parsebytes(
                    f"Content-Type: {ctype}\r\nMIME-Version: 1.0\r\n\r\n".encode("utf-8") + body)
                for part in msg.iter_parts():
                    filename = part.get_filename()
                    if not filename:
                        continue
                    kind = part.get_param("name", header="content-disposition") or "audio"
                    if kind not in ("audio", "music"):
                        kind = "audio"
                    payload = part.get_payload(decode=True)
                    if payload is None:
                        continue
                    saved.append(self._save_upload(kind, filename, payload))
            except ValueError:
                raise
            except Exception as exc:
                raise ValueError(f"multipart illisible : {exc}")
        else:
            qs = parse_qs(parsed.query)
            filename = (qs.get("filename") or ["audio.bin"])[0]
            kind = (qs.get("kind") or ["audio"])[0]
            if kind not in ("audio", "music"):
                kind = "audio"
            saved.append(self._save_upload(kind, filename, body))
        if not saved:
            raise ValueError("aucun fichier reçu (champ multipart 'audio' ou 'music' attendu)")
        return self._json(200, {"files": saved, "audio": next((s for s in saved if s["kind"] == "audio"), None),
                                "music": next((s for s in saved if s["kind"] == "music"), None)})

    def _handle_transcribe(self):
        payload = self._read_json()
        audio = _find_upload(payload.get("upload_id"))
        if not audio:
            raise ValueError("upload_id introuvable ou invalide")
        language = payload.get("language") or None
        if language is not None and not re.fullmatch(r"[a-zA-Z-]{2,10}", str(language)):
            raise ValueError("language invalide")
        music = _find_optional_upload(payload, "music_upload_id")
        result = _transcribe(audio, language)
        result["upload_id"] = payload.get("upload_id")
        # contrat voice-timeline-align : segments/mots/silences/cues + références voix & musique (pass-through)
        scenes = _alignment_scenes_from_segments(result.get("segments") or [])
        block = _produce_alignment(
            scenes, video_duration=float(result.get("duration_seconds") or 0.0), voice=audio, music=music,
            stem=str(payload.get("upload_id") or "transcribe"), demo=bool(result.get("demo")),
            word_hint=("mode démo explicite : timestamps de mots répartis uniformément sur les segments factices — "
                       "à refaire avec un modèle local (STUDIO_WHISPER_MODEL)") if result.get("demo") else None)
        result.update(block)
        return self._json(200, result)

    def _handle_storyboard(self):
        payload = self._read_json()
        audio = _find_optional_upload(payload, "audio_upload_id")
        music = _find_optional_upload(payload, "music_upload_id")
        storyboard = _build_storyboard(payload)
        validation = _validate_storyboard(storyboard)
        # mots horodatés fournis par l'appelant (ex. sortie de /api/transcribe réelle), indexés par texte de segment
        words_by_text: dict[str, list] = {}
        for s in payload.get("segments") or []:
            if isinstance(s, dict) and s.get("text") and isinstance(s.get("words"), list) and s["words"]:
                words_by_text[_norm_text(str(s["text"]))] = s["words"]
        scenes = _alignment_scenes_from_storyboard(storyboard, words_by_text)
        block = _produce_alignment(
            scenes, video_duration=float(storyboard["video"]["duration_seconds"]), voice=audio, music=music,
            stem=f"{audio.stem.split('__')[0]}-storyboard" if audio else "storyboard-sans-audio")
        return self._json(200, {"storyboard": storyboard, "validation": validation,
                                "assets_3d": _validate_assets_3d(storyboard),
                                "skill": payload.get("skill") or DEFAULT_SKILL, **block})

    def _handle_render(self):
        payload = self._read_json()
        storyboard = payload.get("storyboard")
        if not isinstance(storyboard, dict):
            raise ValueError("storyboard manquant")
        validation = _validate_storyboard(storyboard)
        if validation.get("ran") and not validation.get("ok"):
            return self._error(422, "storyboard invalide — rendu refusé", validation=validation)
        audio = _find_upload(payload.get("audio_upload_id"))
        music = _find_upload(payload.get("music_upload_id"))
        if payload.get("audio_upload_id") and not audio:
            raise ValueError("audio_upload_id introuvable")
        if payload.get("music_upload_id") and not music:
            raise ValueError("music_upload_id introuvable")
        use_3d = payload.get("use_3d", True)
        if not isinstance(use_3d, bool):
            raise ValueError("use_3d doit être un booléen")
        music_ducking = payload.get("music_ducking", True)
        if not isinstance(music_ducking, bool):
            raise ValueError("music_ducking doit être un booléen")
        with _RENDER_LOCK:
            result = _render_video(storyboard, audio, music, use_3d=use_3d, music_ducking=music_ducking)
        result["validation"] = validation
        result["assets_3d"] = _validate_assets_3d(storyboard)
        result["audio_used"] = bool(audio)
        result["music_used"] = bool(music)
        return self._json(200 if result.get("ok") else 500, result)


def _port_answers(port: int) -> bool:
    import socket
    for family, addr in ((socket.AF_INET, "127.0.0.1"), (socket.AF_INET6, "::1")):
        try:
            with socket.socket(family, socket.SOCK_STREAM) as s:
                s.settimeout(0.3)
                if s.connect_ex((addr, port)) == 0:
                    return True
        except OSError:
            continue
    return False


def main() -> int:
    if not SKILLS_DIR.is_dir():
        print(f"[studio] attention : dossier de skills introuvable : {SKILLS_DIR}", file=sys.stderr)
    if _port_answers(PORT):
        print(f"[studio] ATTENTION : un autre service répond déjà sur localhost:{PORT}. "
              f"Le studio va tenter de se lier à {HOST}:{PORT} ; si `localhost:{PORT}` mène à l'autre service, "
              f"libérez le port ou lancez : STUDIO_PORT=8010 ./run-studio.sh", file=sys.stderr)
    try:
        httpd = ThreadingHTTPServer((HOST, PORT), Handler)
    except OSError as exc:
        print(f"[studio] impossible d'écouter sur {HOST}:{PORT} ({exc}). Lancez avec un autre port : "
              f"STUDIO_PORT=8010 ./run-studio.sh", file=sys.stderr)
        return 1
    print(f"[studio] http://localhost:{PORT}  (skills: {SKILLS_DIR})", flush=True)
    print(f"[studio] ffmpeg={_tool('ffmpeg')} ffprobe={_tool('ffprobe')} node={_tool('node')} "
          f"faster-whisper={'oui' if _module_ok('faster_whisper') else 'non (mode démo)'} "
          f"Pillow={'oui' if _module_ok('PIL') else 'non'}", flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n[studio] arrêt demandé")
    finally:
        httpd.server_close()
    return 0


def _module_ok(name: str) -> bool:
    try:
        __import__(name)
        return True
    except Exception:
        return False


if __name__ == "__main__":
    raise SystemExit(main())
