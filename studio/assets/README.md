# Manifests 3D du studio

Couche **studio** (hors skills, qui restent inchangés) pour associer des personnages 3D et
des décalques de visage aux scènes d'un storyboard, puis les rendre avec Blender headless,
et pour mixer voix + musique avec un ducking optionnel de la musique.

```
assets/
  characters_manifest.json   v1.1.0 — personnages (.blend/.glb), asset_loader, contrat de décalque + profil de scène
  faces_manifest.json        v1.0.0 — visages PNG RGBA + mapping RGBA complet
  scene_bindings.json        v1.0.0 — scène -> character_id + face_id + camera_preset + anim (optionnel : default)
  characters/<id>.blend|glb  assets modulaires (lus en lecture seule, jamais réécrits)
  faces/<id>.png             décalques PNG RGBA (jamais réécrits)
scripts/
  validate-3d-assets.mjs     validateur manifests + liaisons + storyboard + chemins/SHA assets + en-tête PNG RGBA
  blender_apply_face.py      rendu headless d'une scène : décalque, caméra (preset) et keyframes (anim)
```

## Pourquoi une couche externe ?

Le schéma `storyboard.schema.json` de la skill `roblox-voxel-storytelling` interdit toute
propriété supplémentaire sur une scène (`additionalProperties: false`). Les références 3D
(`character_id`, `face_id`), le cadrage (`camera_preset`) et l'animation (`anim`) vivent donc
dans `scene_bindings.json`, indexés par `scene.id`.
Une scène sans liaison explicite retombe sur le bloc `default` s'il existe (ses champs
`camera_preset`/`anim` s'appliquent alors aussi) ; un champ absent vaut `medium` / `none` pour
le script, et `medium` / `none` côté serveur si aucune référence n'est trouvée.

## `characters_manifest.json` (v1.1.0)

- Asset modulaire par personnage : `format` (`blend` | `glb`) et un ou plusieurs champs parmi
  `asset` (`.blend` ou `.glb`), `glb`, `blend` — chemin **relatif au studio**, confiné sous
  `assets/characters/`, avec `size_bytes` et `sha256` facultatifs mais vérifiés quand présents
  (l'asset primaire, porté par le premier champ déclaré, porte le hash).
- `asset_loader` : contrat de résolution
  - `search_order` : champ `asset` → `glb` → `blend` → chemins conventionnels
    `assets/characters/<character_id>.glb` puis `.blend` (le premier fichier existant gagne) ;
  - `fallback_character_id` / `fallback_asset` : si aucun asset du personnage n'existe,
    le rendu bascule **explicitement** sur `assets/characters/voxel_hero.blend` (signalé dans
    `blender_3d.asset_fallbacks` et `scenes_fallback_asset`) ; si le repli est indisponible
    aussi, la scène échoue et retombe sur le rendu 2D.
- `decal_contract` : `object_default` (`FACE_DECAL`), `uv_mapping_modes`
  (`fit` | `stretch` | `cover`), `decal_contrast_range` `[0, 2]` (1.0 = neutre),
  `camera_presets` (`wide` | `medium` | `close_up`), `animations`
  (`idle_bounce` | `nod` | `shake` | `zoom_in`), `script`.
- `characters[].face_decal` : `object`, `uv_mapping`, `decal_contrast` du personnage.
- `default_face_id` et `faces[]` doivent référencer des visages existants de `faces_manifest.json`.

## `faces_manifest.json` (v1.0.0)

- `format: "PNG"`, `color_mode: "RGBA"` ; chaque visage : `id`, `file` (sous `assets/faces/`, `.png`),
  `mode: "RGBA"` (obligatoire), `format`, `rgba`, `sha256`/`size_bytes` facultatifs.
- Mapping RGBA complet :
  - `rgba_mapping` (niveau manifest) : `format: "PNG"`, `color_type: 6` (truecolour + alpha),
    `channels: ["R","G","B","A"]`, `bit_depth: 8`, `bits_per_pixel: 32`, `alpha_mode: "straight"`
    (alpha non prémultiplié : `A=0` laisse voir le matériau du personnage, `A>0` applique le RGB),
    et `by_character` : pour chaque personnage de `characters_manifest`, son `default_face_id` et
    ses `faces[]` (doivent être identiques au manifest des personnages — contrôle de cohérence).
  - `rgba` (par visage) : `width`, `height`, `channels: "RGBA"`, `bit_depth: 8`, `color_type: 6`,
    `alpha_mode: "straight"`. Le validateur lit l'en-tête IHDR réel des PNG (sans dépendance)
    et rejette tout PNG qui n'est pas RGBA 8 bits ou dont les dimensions déclarées diffèrent.

## Profil de scène (`camera_preset`, `anim`)

| `camera_preset` | Effet |
|---|---|
| `medium` | caméra de l'asset inchangée (défaut) |
| `wide` | recul : personnage en pied avec de l'environnement (remplit ~40 % de la hauteur) |
| `close_up` | rapprochement : vise le centre de `FACE_DECAL` (tête + épaules, ~72 %) |

| `anim` | Effet (keyframes sur 24 frames à 24 i/s) | Frame rendue par défaut |
|---|---|---|
| `none` | aucune animation (défaut du script) | 1 |
| `idle_bounce` | translation Z douce du personnage (pivot `STUDIO_ANIM_ROOT`) | 7 |
| `nod` | rotation X de la tête (`HEAD*`/`CAP*`/`FACE_DECAL` via `STUDIO_ANIM_HEAD_PIVOT`) | 12 |
| `shake` | oscillation latérale amortie en X (`STUDIO_ANIM_ROOT`) | 13 |
| `zoom_in` | la caméra avance vers sa cible (facteurs 1.60 → 1.0 → 0.62) | 24 |

Une image fixe est rendue par scène, à la frame représentative ; `--frame N` force la frame.

## Validation

```sh
cd studio
node scripts/validate-3d-assets.mjs                          # manifests + liaisons (5 scènes)
node scripts/validate-3d-assets.mjs --storyboard sb.json     # vérifie en plus chaque scène du storyboard
node scripts/validate-3d-assets.mjs --json                   # résumé exploitable par le serveur
node scripts/validate-3d-assets.mjs --no-check-files         # ignore existence, SHA-256 et en-tête PNG
```

Codes de sortie : `0` valide, `1` invalide, `2` usage. Aucune dépendance npm.
Le résumé `--json` expose `asset_loader`, `rgba_mapping`, les assets par personnage
(`asset`, `asset_field`, `asset_format`) et, par scène résolue, `camera_preset` et `anim`.

## Rendu Blender headless

```sh
/Applications/Blender.app/Contents/MacOS/Blender -b --factory-startup --python-exit-code 3 \
  --python scripts/blender_apply_face.py -- \
  --blend assets/characters/voxel_hero.blend --face assets/faces/happy.png --out /tmp/scene-00.png \
  --uv-mapping fit --decal-contrast 1.0 --camera-preset medium --anim nod
# variante GLB (asset sans lumières : le script ajoute un éclairage studio de repli) :
#   --blend assets/characters/voxel_scout.glb --camera-preset wide --anim zoom_in
```

`--blend` accepte un `.blend` (`open_mainfile`) ou un `.glb`/`.gltf` (import glTF dans une scène
vide ; lumières/monde studio ajoutés si absents → `gltf_added_lighting: true`).
Le script émet une ligne `STUDIO_BLENDER_RESULT <json>` (`ok`, `fallback`, `reason`,
`asset_format`, `camera_preset_info`, `anim_frame`, `anim_keyframes`, `animated`…).
Codes : `0` succès, `3` dépendance/asset manquant (repli), `5` erreur d'exécution (repli).
Il ne sauvegarde jamais l'asset (`.blend`/`.glb`) ni le PNG (`source_modified: false`).

## Intégration serveur (`server.py`)

- `POST /api/storyboard` et `POST /api/render` renvoient `assets_3d` (résultat du validateur).
- `POST /api/render` accepte `use_3d` (booléen, défaut `true`) : chaque scène est rendue par
  `scripts/blender_apply_face.py` avec son asset modulaire, son `camera_preset` et son `anim` ;
  si Blender, l'asset ou le PNG manque, la scène retombe **explicitement** sur le rendu 2D
  actuel (Pillow, sinon lavfi). La réponse expose `renderer` et `blender_3d` (`scenes_3d`,
  `scenes_fallback`, `fallback_reason`, `fallback_scenes`, `scenes_fallback_asset`,
  `asset_fallbacks`, `attempts` avec `asset`, `asset_format`, `camera_preset`, `anim`,
  `anim_frame`, `animated`…).
- **Mix audio et ducking** : `POST /api/render` accepte `music_ducking` (booléen, défaut `true`).
  Quand une voix et une musique sont fournies, le mix final FFmpeg applique
  `sidechaincompress` (voix en key via `asplit`, musique en sidechain : `threshold=0.03`,
  `ratio=8`, `attack=15`, `release=350`, `makeup=1`, `level_sc=1`) puis `amix`. Le ducking
  n'agit que dans le MP4 de sortie : les pistes source ne sont jamais réécrites. Si ffmpeg
  échoue avec le ducking, un nouvel essai est fait sans (avec `fallback_reason`). La réponse
  expose `audio_mix` (`voice`, `music`, `voice_volume`, `music_volume`, `ducking{requested,
  applicable, applied, filter, params, detail, fallback_reason}`, `output_only: true`,
  `sources_modified: false`). La case « Ducker la musique » de l'interface envoie ce champ.
- `GET /api/health` indique `blender`, `blender_3d.*`, `audio_mix`
  (`music_ducking_default`, `music_ducking_filter`) et la présence du validateur / script.
- Variables : `STUDIO_BLENDER`, `STUDIO_BLENDER_SAMPLES` (défaut 16), `STUDIO_BLENDER_TIMEOUT` (défaut 240 s).

## Assets de démonstration

Les fichiers livrés (`voxel_hero.blend`, `voxel_scout.glb`, `neutral.png`, `happy.png`,
`surprised.png`) sont des **placeholders** (`"placeholder": true`) générés localement pour
valider le pipeline de bout en bout. Ils sont à remplacer par les personnages et visages de
production (mettre alors à jour `sha256`/`size_bytes`).
