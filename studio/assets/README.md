# Manifests 3D du studio

Couche **studio** (hors skills, qui restent inchangés) pour associer des personnages 3D et
des décalques de visage aux scènes d'un storyboard, puis les rendre avec Blender headless.

```
assets/
  characters_manifest.json   v1.1.0 — personnages (.blend) + contrat de décalque (face_decal)
  faces_manifest.json        v1.0.0 — visages PNG RGBA
  scene_bindings.json        v1.0.0 — scène de storyboard -> character_id + face_id (optionnel : default)
  characters/<id>.blend      fichiers Blender (lus en lecture seule, jamais réécrits)
  faces/<id>.png             décalques PNG RGBA (jamais réécrits)
scripts/
  validate-3d-assets.mjs     validateur manifests + liaisons + storyboard + chemins assets
  blender_apply_face.py      rendu headless d'une scène avec le décalque appliqué sur FACE_DECAL
```

## Pourquoi une couche externe ?

Le schéma `storyboard.schema.json` de la skill `roblox-voxel-storytelling` interdit toute
propriété supplémentaire sur une scène (`additionalProperties: false`). Les références 3D
(`character_id`, `face_id`) vivent donc dans `scene_bindings.json`, indexées par `scene.id`.
Une scène sans liaison explicite retombe sur le bloc `default` s'il existe.

## `characters_manifest.json` (v1.1.0)

- `characters[].blend` : chemin **relatif au studio**, confiné sous `assets/characters/`, extension `.blend`,
  avec `size_bytes` et `sha256` facultatifs mais vérifiés quand présents.
- `characters[].face_decal` : `object` (nom de l'objet maillé qui porte le décalque, `FACE_DECAL`),
  `uv_mapping` ∈ `fit` | `stretch` | `cover`, `decal_contrast` ∈ `[0, 2]` (1.0 = neutre).
- `default_face_id` et `faces[]` doivent référencer des visages existants de `faces_manifest.json`.

## `faces_manifest.json` (v1.0.0)

Chaque visage : `id`, `file` (sous `assets/faces/`, `.png`), `mode: "RGBA"` (obligatoire), `sha256`/`size_bytes` facultatifs.

## Validation

```sh
cd studio
node scripts/validate-3d-assets.mjs                          # manifests + liaisons (5 scènes)
node scripts/validate-3d-assets.mjs --storyboard sb.json     # vérifie en plus chaque scène du storyboard
node scripts/validate-3d-assets.mjs --json                   # résumé exploitable par le serveur
node scripts/validate-3d-assets.mjs --no-check-files         # ignore existence et SHA-256 des assets
```

Codes de sortie : `0` valide, `1` invalide, `2` usage. Aucune dépendance npm.

## Rendu Blender headless

```sh
/Applications/Blender.app/Contents/MacOS/Blender -b --factory-startup --python-exit-code 3 \
  --python scripts/blender_apply_face.py -- \
  --blend assets/characters/voxel_hero.blend --face assets/faces/happy.png --out /tmp/scene-00.png \
  --uv-mapping fit --decal-contrast 1.0
```

Le script émet une ligne `STUDIO_BLENDER_RESULT <json>` (`ok`, `fallback`, `reason`…).
Codes : `0` succès, `3` dépendance/asset manquant (repli), `5` erreur d'exécution (repli).
Il ne sauvegarde jamais le `.blend` ni le PNG.

## Intégration serveur (`server.py`)

- `POST /api/storyboard` et `POST /api/render` renvoient `assets_3d` (résultat du validateur).
- `POST /api/render` accepte `use_3d` (booléen, défaut `true`) : chaque scène est rendue par
  `scripts/blender_apply_face.py` ; si Blender, le `.blend` ou le PNG manque, la scène retombe
  **explicitement** sur le rendu 2D actuel (Pillow, sinon lavfi). La réponse expose
  `renderer` et `blender_3d` (`scenes_3d`, `scenes_fallback`, `fallback_reason`, `fallback_scenes`, `attempts`).
- `GET /api/health` indique `blender`, `blender_3d.*` et la présence du validateur / script.
- Variables : `STUDIO_BLENDER` (chemin Blender), `STUDIO_BLENDER_SAMPLES` (défaut 16), `STUDIO_BLENDER_TIMEOUT` (défaut 240 s).

## Assets de démonstration

Les fichiers livrés (`voxel_hero.blend`, `neutral.png`, `happy.png`, `surprised.png`) sont des
**placeholders** (`"placeholder": true`) générés localement pour valider le pipeline de bout en bout.
Ils sont à remplacer par les personnages et visages de production (mettre alors à jour `sha256`/`size_bytes`).
