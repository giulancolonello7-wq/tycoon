---
name: voice-timeline-align
description: Analyse local voice recordings to produce word- and phrase-level timestamps, transcription, silence and emphasis cues for scene cuts and subtitles; preserve the voice and music source files unchanged and attach the music file reference to the edit.
---

# voice-timeline-align

## Invariants testables

1. `voice_track.file` always references the original voice recording; `content_modified` is always `false`. Never write, replace, denoise, normalize, pitch-shift, time-stretch, separate or otherwise transform the voice audio.
2. `music_track.file` and `music_track.duration_seconds` are metadata references only; `processing` is always `none`. Never separate, analyse, edit, normalize, loop, time-stretch, filter or rewrite the music file.
3. Analyse only the voice recording for transcription, word/phrase timestamps, silences and emphasis. Music is not an analysis input.
4. Store all timestamps as seconds from the beginning of the source voice timeline. Every interval satisfies `0 <= start_seconds < end_seconds <= video_duration_seconds`; word intervals also fit inside their parent segment and the voice duration.
5. Every word belongs to exactly one existing segment. The ordered words of a segment, joined with single spaces, must reproduce that segment's `transcript` after Unicode NFC normalization and whitespace normalization.
6. Word intervals are chronological and non-overlapping. Silence intervals are chronological, non-overlapping and do not overlap a word interval. Emphasis and subtitle cues may overlap words.
7. Scene and subtitle decisions are recommendations derived from voice timing. They must not alter either source audio file or claim that an audio mix has been rendered.

## Workflow

1. Receive the original voice recording, target video duration and the music file reference. Do not request stems or separated tracks.
2. Inspect only the voice recording locally. Use an installed local transcription/alignment tool when available; otherwise mark uncertain words or timestamps for review instead of inventing precision. Record the tool/version in the project log outside this contract when available.
3. Produce the phrase-level `segments`, word-level `words`, detected `silences` and editorial `cues`. Keep timestamps on the original voice timeline; do not time-stretch or shift the audio to make the storyboard fit.
4. Add the music file path and its known source duration to `music_track`. Do not open it for analysis or processing. If its duration is unknown, obtain it from trusted existing metadata or leave this skill's input incomplete rather than guessing.
5. Save the alignment JSON in the edit project, then run `node scripts/validate-voice-alignment.mjs <alignment.json>`.
6. Resolve every validation error. Review uncertain transcription and boundary timestamps against the original voice recording; keep the recording unchanged.
7. Pass the validated timing data to the scene/subtitle editor. The downstream renderer may place the original voice and referenced music in the project mix, but this skill does not render or modify either track.

## Critères de Done

- `schemas/voice-alignment.schema.json` accepts the output under JSON Schema Draft 2020-12.
- `scripts/validate-voice-alignment.mjs` exits `0` for a valid alignment and non-zero for malformed JSON, missing/extra fields, invalid intervals, missing segment references, word/transcript mismatch or forbidden processing flags.
- Every spoken phrase has a segment and word-level timestamps; uncertain recognition is explicitly marked in the transcription workflow and is not silently guessed.
- Silence and emphasis cues are within the video timeline and do not contradict word intervals.
- The original voice and music files remain byte-for-byte unchanged. When hashes are supplied, downstream file-integrity checks can compare them with the source files.
- The music file path and source duration are recorded; no claim is made that the music has been analysed or transformed.

## Contrats et fichiers

- `schemas/voice-alignment.schema.json` — contrat strict : `voice_track`, `music_track`, `segments`, `words`, `silences`, `cues`.
- `fixtures/voice-alignment.example.json` — exemple de référence sur 15 secondes.
- `scripts/validate-voice-alignment.mjs` — validateur Node autonome, sans dépendance npm.
- `voice_track.sha256` et `music_track.sha256` sont facultatifs ; lorsqu'ils sont présents, ils doivent être des SHA-256 hexadécimaux de 64 caractères.
- Le validateur contrôle la structure et la cohérence temporelle. Il ne transcrit pas l'audio, ne vérifie pas la vérité linguistique et ne calcule pas les hashes.
- Option `--check-files` : vérifie que les chemins `voice_track.file` et `music_track.file`, relatifs au dossier du JSON (ou absolus), existent.

## Limites et délégation

- Transcription/alignment local : utiliser un outil déjà installé et gratuit sur la machine, par exemple `whisper.cpp` si présent. La disponibilité, les modèles compatibles et les options CLI dépendent de la version installée ; vérifier `whisper-cli --help` avant de l'appeler.
- Découpage des scènes et génération des sous-titres : déléguer à `media-motion` ou au skill storyboard du projet, en transmettant uniquement l'alignement validé.
- Vérification d'une transcription douteuse ou d'un bug de validation : déléguer à `debug-qa`.
- Modifications du code du pipeline ou du validateur : déléguer à `code`.
- Le moteur de rendu (Remotion, HTML/Canvas ou FFmpeg) reste choisi par `media-motion` selon la cible. Ce skill ne choisit pas le moteur.

## REFUSE

- Refuse Demucs, la séparation de pistes, l'extraction de stems ou toute opération visant à isoler la voix et la musique.
- Refuse toute modification du contenu vocal ou musical : nettoyage, denoise, EQ, compression, normalisation, gain créatif, changement de pitch, time-stretch, boucle, filtre, remix ou remplacement.
- Refuse d'utiliser la musique comme source de transcription, de détection de silences ou de détection d'emphase.
- Refuse d'inventer une transcription, des timestamps ou une durée de musique. Une incertitude doit rester explicite et être revue.
- Refuse de générer ou rendre la vidéo, de mixer les pistes, de créer des SFX ou de prendre la responsabilité de la direction artistique complète.
