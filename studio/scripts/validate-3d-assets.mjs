#!/usr/bin/env node
// Validateur des manifests 3D du studio (aucune dépendance npm).
//
//   node scripts/validate-3d-assets.mjs [options]
//
// Vérifie :
//   - assets/characters_manifest.json (version 1.1.0) : personnages, bloc face_decal
//     (object, uv_mapping ∈ fit|stretch|cover, decal_contrast ∈ [0, 2]), default_face_id,
//     chemins .blend sous assets/characters/ ;
//   - assets/faces_manifest.json : visages PNG RGBA, chemins sous assets/faces/ ;
//   - assets/scene_bindings.json : chaque scène référence un character_id et un face_id
//     existants ; avec --storyboard, chaque scène du storyboard doit pouvoir être résolue
//     (liaison explicite par scene_id, sinon bloc `default`) ;
//   - chemins assets : existence des fichiers, confinement sous assets_root, SHA-256
//     identique au manifest quand il est fourni (désactivable avec --no-check-files).
//
// Options :
//   --characters <f>   manifest personnages   (défaut assets/characters_manifest.json)
//   --faces <f>        manifest visages       (défaut assets/faces_manifest.json)
//   --bindings <f>     liaisons de scènes     (défaut assets/scene_bindings.json)
//   --storyboard <f>   storyboard JSON à vérifier scène par scène (roblox-voxel-storytelling)
//   --no-check-files   ne vérifie ni l'existence ni les SHA-256 des assets
//   --json             sortie JSON (résumé + scènes résolues)
//
// Codes de sortie : 0 valide, 1 invalide, 2 usage.

import fs from 'node:fs';
import path from 'node:path';
import crypto from 'node:crypto';
import process from 'node:process';

const EXIT_OK = 0;
const EXIT_INVALID = 1;
const EXIT_USAGE = 2;

const CHARACTERS_VERSION = '1.1.0';
const SEMVER = /^\d+\.\d+\.\d+$/u;
const ID_PATTERN = /^[a-z0-9][a-z0-9_-]*$/u;
const SCENE_ID_PATTERN = /^[A-Za-z0-9][A-Za-z0-9._-]*$/u;
const SHA256 = /^[a-f0-9]{64}$/u;
const UV_MAPPINGS = ['fit', 'stretch', 'cover'];
const CAMERA_PRESETS = ['wide', 'medium', 'close_up'];
const ANIMATIONS = ['idle_bounce', 'nod', 'shake', 'zoom_in'];
const ASSET_FORMATS = ['blend', 'glb'];
const CONTRAST_MIN = 0.0;
const CONTRAST_MAX = 2.0;
const CHARACTERS_ROOT = 'assets/characters';
const FACES_ROOT = 'assets/faces';
const PNG_SIGNATURE = Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]);

const errors = [];
const warnings = [];
// mapping RGBA du manifest des visages (rempli par validateFacesManifest, recoupé avec les personnages)
const facesExtra = { rgbaMapping: null };

function fail(message) {
  errors.push(message);
}

function warn(message) {
  warnings.push(message);
}

function isObject(v) {
  return v !== null && typeof v === 'object' && !Array.isArray(v);
}

function exactKeys(obj, allowed, required, label) {
  if (!isObject(obj)) {
    fail(`${label} doit être un objet`);
    return false;
  }
  for (const key of Object.keys(obj)) {
    if (!allowed.includes(key)) fail(`${label}.${key} : propriété non autorisée`);
  }
  for (const key of required) {
    if (!Object.hasOwn(obj, key)) fail(`${label}.${key} : propriété requise manquante`);
  }
  return true;
}

function nonEmptyString(v, label, pattern = null) {
  if (typeof v !== 'string' || v.trim().length === 0) {
    fail(`${label} doit être une chaîne non vide`);
    return false;
  }
  if (pattern && !pattern.test(v)) {
    fail(`${label} invalide : « ${v} » (attendu ${pattern})`);
    return false;
  }
  return true;
}

function readJson(file, label) {
  let raw;
  try {
    raw = fs.readFileSync(file, 'utf8');
  } catch (e) {
    fail(`${label} illisible : ${file} (${e.code || e.message})`);
    return null;
  }
  try {
    const data = JSON.parse(raw);
    if (!isObject(data)) {
      fail(`${label} : la racine doit être un objet JSON (${file})`);
      return null;
    }
    return data;
  } catch (e) {
    fail(`${label} : JSON invalide dans ${file} (${e.message})`);
    return null;
  }
}

// Chemin relatif au studio, normalisé, confiné sous assets_root, avec l'extension attendue.
function checkAssetPath(value, label, root, ext) {
  if (!nonEmptyString(value, label)) return null;
  if (path.isAbsolute(value) || /^[A-Za-z]:[\\/]/u.test(value)) {
    fail(`${label} doit être un chemin relatif au studio : ${value}`);
    return null;
  }
  if (value.includes('\\')) {
    fail(`${label} doit utiliser des séparateurs « / » : ${value}`);
    return null;
  }
  const norm = path.posix.normalize(value);
  if (norm !== value || norm.startsWith('../') || norm.includes('/../')) {
    fail(`${label} doit être un chemin normalisé sans « .. » : ${value}`);
    return null;
  }
  if (!norm.startsWith(`${root}/`)) {
    fail(`${label} doit être sous ${root}/ : ${value}`);
    return null;
  }
  if (!norm.toLowerCase().endsWith(ext)) {
    fail(`${label} doit pointer vers un fichier ${ext} : ${value}`);
    return null;
  }
  return norm;
}

function sha256File(file) {
  return crypto.createHash('sha256').update(fs.readFileSync(file)).digest('hex');
}

// En-tête PNG (IHDR) lu directement dans les octets, sans dépendance : dimensions, profondeur, type de couleur.
// color_type 6 = truecolour + alpha (RGBA).
function pngInfo(abs) {
  let buf;
  try {
    buf = fs.readFileSync(abs);
  } catch {
    return null;
  }
  if (buf.length < 33 || !buf.subarray(0, 8).equals(PNG_SIGNATURE)) return null;
  if (buf.toString('latin1', 12, 16) !== 'IHDR') return null;
  return {
    width: buf.readUInt32BE(16),
    height: buf.readUInt32BE(20),
    bit_depth: buf.readUInt8(24),
    color_type: buf.readUInt8(25),
    interlace: buf.readUInt8(28),
  };
}

const ASSET_EXT = { blend: '.blend', glb: '.glb' };

function assetCandidates(ch) {
  // ordre de résolution : champ `asset`, puis `glb`, puis `blend` (le premier existant sur disque gagne)
  const out = [];
  if (typeof ch.asset === 'string') out.push({ field: 'asset', rel: ch.asset });
  if (typeof ch.glb === 'string') out.push({ field: 'glb', rel: ch.glb });
  if (typeof ch.blend === 'string') out.push({ field: 'blend', rel: ch.blend });
  return out;
}

function checkAssetFile(rel, label, checkFiles, expectedSha, expectedSize) {
  const abs = path.resolve(process.cwd(), rel);
  const info = { path: rel, abs, exists: fs.existsSync(abs), isFile: false, sha256_ok: null, size_ok: null };
  if (info.exists) {
    try {
      info.isFile = fs.statSync(abs).isFile();
    } catch {
      info.isFile = false;
    }
  }
  if (!checkFiles) return info;
  if (!info.exists || !info.isFile) {
    fail(`${label} : fichier introuvable : ${rel}`);
    return info;
  }
  if (expectedSize !== undefined && expectedSize !== null) {
    const size = fs.statSync(abs).size;
    info.size_ok = size === expectedSize;
    if (!info.size_ok) fail(`${label} : taille ${size} ≠ ${expectedSize} déclarée dans le manifest (${rel})`);
  }
  if (expectedSha) {
    const sha = sha256File(abs);
    info.sha256_ok = sha === expectedSha;
    if (!info.sha256_ok) fail(`${label} : SHA-256 ${sha} ≠ ${expectedSha} déclaré dans le manifest (${rel})`);
  }
  return info;
}

function parseArgs(argv) {
  const opts = {
    characters: 'assets/characters_manifest.json',
    faces: 'assets/faces_manifest.json',
    bindings: 'assets/scene_bindings.json',
    storyboard: null,
    checkFiles: true,
    json: false,
  };
  const valueOpts = { '--characters': 'characters', '--faces': 'faces', '--bindings': 'bindings', '--storyboard': 'storyboard' };
  for (let i = 0; i < argv.length; i += 1) {
    const arg = argv[i];
    if (arg === '--no-check-files') opts.checkFiles = false;
    else if (arg === '--json') opts.json = true;
    else if (arg === '--help' || arg === '-h') return { help: true };
    else if (Object.hasOwn(valueOpts, arg)) {
      const val = argv[i + 1];
      if (!val || val.startsWith('--')) return { usageError: `valeur manquante pour ${arg}` };
      opts[valueOpts[arg]] = val;
      i += 1;
    } else return { usageError: `option inconnue : ${arg}` };
  }
  return opts;
}

function validateFacesManifest(manifest, checkFiles) {
  const faces = new Map();
  const label = 'faces_manifest';
  if (!exactKeys(manifest, ['manifest', 'version', 'description', 'assets_root', 'format', 'color_mode', 'rgba_mapping', 'faces'], ['manifest', 'version', 'assets_root', 'rgba_mapping', 'faces'], label)) return faces;
  if (manifest.manifest !== 'faces_manifest') fail(`${label}.manifest doit valoir "faces_manifest"`);
  if (typeof manifest.version !== 'string' || !SEMVER.test(manifest.version)) fail(`${label}.version doit être un semver (x.y.z)`);
  if (manifest.assets_root !== FACES_ROOT) fail(`${label}.assets_root doit valoir "${FACES_ROOT}"`);
  if (manifest.format !== undefined && manifest.format !== 'PNG') fail(`${label}.format doit valoir "PNG"`);
  if (manifest.color_mode !== undefined && manifest.color_mode !== 'RGBA') fail(`${label}.color_mode doit valoir "RGBA"`);

  // --- mapping RGBA complet (niveau manifest)
  const rm = manifest.rgba_mapping;
  if (rm !== undefined) {
    const ml = `${label}.rgba_mapping`;
    if (exactKeys(rm, ['format', 'color_type', 'color_type_meaning', 'channels', 'bit_depth', 'bits_per_pixel', 'alpha_mode', 'alpha_usage', 'by_character'], ['format', 'color_type', 'channels', 'bit_depth', 'alpha_mode', 'by_character'], ml)) {
      if (rm.format !== 'PNG') fail(`${ml}.format doit valoir "PNG"`);
      if (rm.color_type !== 6) fail(`${ml}.color_type doit valoir 6 (truecolour + alpha, RGBA)`);
      if (JSON.stringify(rm.channels) !== JSON.stringify(['R', 'G', 'B', 'A'])) fail(`${ml}.channels doit valoir ["R","G","B","A"]`);
      if (rm.bit_depth !== 8) fail(`${ml}.bit_depth doit valoir 8`);
      if (rm.bits_per_pixel !== undefined && rm.bits_per_pixel !== 32) fail(`${ml}.bits_per_pixel doit valoir 32`);
      if (rm.alpha_mode !== 'straight') fail(`${ml}.alpha_mode doit valoir "straight" (alpha non prémultiplié)`);
      if (!isObject(rm.by_character)) fail(`${ml}.by_character doit être un objet { character_id: { default_face_id, faces } }`);
      else {
        facesExtra.rgbaMapping = rm;
        for (const [cid, entry] of Object.entries(rm.by_character)) {
          const el = `${ml}.by_character.${cid}`;
          if (!ID_PATTERN.test(cid)) fail(`${el} : character_id invalide`);
          if (!exactKeys(entry, ['default_face_id', 'faces'], ['default_face_id', 'faces'], el)) continue;
          nonEmptyString(entry.default_face_id, `${el}.default_face_id`, ID_PATTERN);
          if (!Array.isArray(entry.faces) || entry.faces.length === 0) fail(`${el}.faces doit être un tableau non vide`);
          else {
            for (const fid of entry.faces) {
              if (typeof fid !== 'string' || !manifest.faces.some((f) => f && f.id === fid)) fail(`${el}.faces référence un visage inconnu : ${JSON.stringify(fid)}`);
            }
            if (typeof entry.default_face_id === 'string' && !entry.faces.includes(entry.default_face_id)) fail(`${el}.default_face_id (${entry.default_face_id}) doit figurer dans ${el}.faces`);
          }
        }
      }
    }
  }

  if (!Array.isArray(manifest.faces) || manifest.faces.length === 0) {
    fail(`${label}.faces doit être un tableau non vide`);
    return faces;
  }
  const keys = ['id', 'name', 'description', 'file', 'format', 'mode', 'rgba', 'placeholder', 'sha256', 'size_bytes', 'tags'];
  const required = ['id', 'name', 'file', 'mode', 'rgba'];
  manifest.faces.forEach((face, i) => {
    const fl = `${label}.faces[${i}]`;
    if (!exactKeys(face, keys, required, fl)) return;
    nonEmptyString(face.id, `${fl}.id`, ID_PATTERN);
    nonEmptyString(face.name, `${fl}.name`);
    if (face.description !== undefined) nonEmptyString(face.description, `${fl}.description`);
    if (face.mode !== 'RGBA') fail(`${fl}.mode doit valoir "RGBA" (décalque PNG RGBA)`);
    if (face.format !== undefined && face.format !== 'PNG') fail(`${fl}.format doit valoir "PNG"`);
    if (face.placeholder !== undefined && typeof face.placeholder !== 'boolean') fail(`${fl}.placeholder doit être un booléen`);
    if (face.sha256 !== undefined && (typeof face.sha256 !== 'string' || !SHA256.test(face.sha256))) fail(`${fl}.sha256 doit être 64 caractères hexadécimaux minuscules`);
    if (face.size_bytes !== undefined && (!Number.isInteger(face.size_bytes) || face.size_bytes <= 0)) fail(`${fl}.size_bytes doit être un entier > 0`);
    if (face.tags !== undefined && (!Array.isArray(face.tags) || face.tags.some((t) => typeof t !== 'string' || !t.trim()))) fail(`${fl}.tags doit être un tableau de chaînes non vides`);

    // --- mapping RGBA par visage
    let rgba = null;
    if (exactKeys(face.rgba, ['width', 'height', 'channels', 'bit_depth', 'color_type', 'alpha_mode'], ['width', 'height', 'channels', 'bit_depth', 'color_type', 'alpha_mode'], `${fl}.rgba`)) {
      const rl = `${fl}.rgba`;
      if (!Number.isInteger(face.rgba.width) || face.rgba.width <= 0) fail(`${rl}.width doit être un entier > 0`);
      if (!Number.isInteger(face.rgba.height) || face.rgba.height <= 0) fail(`${rl}.height doit être un entier > 0`);
      if (face.rgba.channels !== 'RGBA') fail(`${rl}.channels doit valoir "RGBA"`);
      if (face.rgba.bit_depth !== 8) fail(`${rl}.bit_depth doit valoir 8`);
      if (face.rgba.color_type !== 6) fail(`${rl}.color_type doit valoir 6 (RGBA)`);
      if (face.rgba.alpha_mode !== 'straight') fail(`${rl}.alpha_mode doit valoir "straight"`);
      rgba = face.rgba;
    }

    const rel = checkAssetPath(face.file, `${fl}.file`, FACES_ROOT, '.png');
    const asset = rel ? checkAssetFile(rel, `${fl}.file`, checkFiles, face.sha256, face.size_bytes) : null;
    if (rel && rgba && checkFiles && asset && asset.isFile) {
      const abs = path.resolve(process.cwd(), rel);
      const info = pngInfo(abs);
      if (!info) fail(`${fl}.file : PNG illisible (en-tête IHDR absent) : ${rel}`);
      else {
        if (info.color_type !== 6 || info.bit_depth !== 8) {
          fail(`${fl}.file : le PNG n'est pas RGBA 8 bits (color_type=${info.color_type}, bit_depth=${info.bit_depth}) : ${rel}`);
        }
        if (info.width !== rgba.width || info.height !== rgba.height) {
          fail(`${fl}.rgba : dimensions déclarées ${rgba.width}x${rgba.height} ≠ PNG réel ${info.width}x${info.height} (${rel})`);
        }
        if (info.bit_depth !== rgba.bit_depth || info.color_type !== rgba.color_type) {
          fail(`${fl}.rgba : profondeur/type déclarés (${rgba.bit_depth} bits, color_type ${rgba.color_type}) ≠ PNG réel (${info.bit_depth} bits, color_type ${info.color_type}) (${rel})`);
        }
      }
    }
    if (typeof face.id === 'string') {
      if (faces.has(face.id)) fail(`${fl}.id dupliqué : ${face.id}`);
      else faces.set(face.id, { ...face, asset });
    }
  });
  return faces;
}

function validateCharactersManifest(manifest, faces, checkFiles) {
  const characters = new Map();
  const label = 'characters_manifest';
  const keys = ['manifest', 'version', 'description', 'assets_root', 'asset_loader', 'decal_contract', 'characters'];
  if (!exactKeys(manifest, keys, ['manifest', 'version', 'assets_root', 'characters'], label)) return characters;
  if (manifest.manifest !== 'characters_manifest') fail(`${label}.manifest doit valoir "characters_manifest"`);
  if (manifest.version !== CHARACTERS_VERSION) fail(`${label}.version doit valoir "${CHARACTERS_VERSION}" (reçu : ${JSON.stringify(manifest.version)})`);
  if (manifest.assets_root !== CHARACTERS_ROOT) fail(`${label}.assets_root doit valoir "${CHARACTERS_ROOT}"`);

  // --- chargement modulaire .blend/.glb : contrat + repli explicite sur voxel_hero.blend
  let loader = null;
  if (manifest.asset_loader !== undefined) {
    const ll = `${label}.asset_loader`;
    if (exactKeys(manifest.asset_loader, ['formats', 'extensions', 'naming', 'search_order', 'fallback_character_id', 'fallback_asset', 'note'], ['formats', 'extensions', 'fallback_character_id', 'fallback_asset'], ll)) {
      if (JSON.stringify(manifest.asset_loader.formats) !== JSON.stringify(ASSET_FORMATS)) fail(`${ll}.formats doit valoir ${JSON.stringify(ASSET_FORMATS)}`);
      if (JSON.stringify(manifest.asset_loader.extensions) !== JSON.stringify(ASSET_FORMATS.map((f) => ASSET_EXT[f]))) fail(`${ll}.extensions doit valoir ${JSON.stringify(ASSET_FORMATS.map((f) => ASSET_EXT[f]))}`);
      if (manifest.asset_loader.naming !== undefined) nonEmptyString(manifest.asset_loader.naming, `${ll}.naming`);
      if (manifest.asset_loader.note !== undefined) nonEmptyString(manifest.asset_loader.note, `${ll}.note`);
      if (manifest.asset_loader.search_order !== undefined && (!Array.isArray(manifest.asset_loader.search_order) || manifest.asset_loader.search_order.some((s) => typeof s !== 'string' || !s.trim()))) fail(`${ll}.search_order doit être un tableau de chaînes non vides`);
      nonEmptyString(manifest.asset_loader.fallback_character_id, `${ll}.fallback_character_id`, ID_PATTERN);
      const frel = nonEmptyString(manifest.asset_loader.fallback_asset, `${ll}.fallback_asset`) ? checkAssetPath(manifest.asset_loader.fallback_asset, `${ll}.fallback_asset`, CHARACTERS_ROOT, '.blend') : null;
      const finfo = frel ? checkAssetFile(frel, `${ll}.fallback_asset`, checkFiles) : null;
      loader = { ...manifest.asset_loader, fallback_rel: frel, fallback_asset: finfo };
    }
  }

  if (manifest.decal_contract !== undefined) {
    const dc = manifest.decal_contract;
    const dl = `${label}.decal_contract`;
    if (exactKeys(dc, ['object_default', 'uv_mapping_modes', 'decal_contrast_range', 'decal_contrast_neutral', 'camera_presets', 'animations', 'script'], [], dl)) {
      if (dc.object_default !== undefined) nonEmptyString(dc.object_default, `${dl}.object_default`);
      if (dc.uv_mapping_modes !== undefined && JSON.stringify(dc.uv_mapping_modes) !== JSON.stringify(UV_MAPPINGS)) {
        fail(`${dl}.uv_mapping_modes doit valoir ${JSON.stringify(UV_MAPPINGS)}`);
      }
      if (dc.decal_contrast_range !== undefined && JSON.stringify(dc.decal_contrast_range) !== JSON.stringify([CONTRAST_MIN, CONTRAST_MAX])) {
        fail(`${dl}.decal_contrast_range doit valoir [${CONTRAST_MIN}, ${CONTRAST_MAX}]`);
      }
      if (dc.decal_contrast_neutral !== undefined && dc.decal_contrast_neutral !== 1.0) fail(`${dl}.decal_contrast_neutral doit valoir 1.0`);
      if (dc.camera_presets !== undefined && JSON.stringify(dc.camera_presets) !== JSON.stringify(CAMERA_PRESETS)) fail(`${dl}.camera_presets doit valoir ${JSON.stringify(CAMERA_PRESETS)}`);
      if (dc.animations !== undefined && JSON.stringify(dc.animations) !== JSON.stringify(ANIMATIONS)) fail(`${dl}.animations doit valoir ${JSON.stringify(ANIMATIONS)}`);
      if (dc.script !== undefined) nonEmptyString(dc.script, `${dl}.script`);
    }
  }
  if (!Array.isArray(manifest.characters) || manifest.characters.length === 0) {
    fail(`${label}.characters doit être un tableau non vide`);
    return characters;
  }
  const keysChar = ['id', 'name', 'description', 'placeholder', 'format', 'asset', 'blend', 'glb', 'size_bytes', 'sha256', 'default_face_id', 'faces', 'face_decal', 'tags'];
  const requiredChar = ['id', 'name', 'default_face_id', 'face_decal'];
  manifest.characters.forEach((ch, i) => {
    const cl = `${label}.characters[${i}]`;
    if (!exactKeys(ch, keysChar, requiredChar, cl)) return;
    nonEmptyString(ch.id, `${cl}.id`, ID_PATTERN);
    nonEmptyString(ch.name, `${cl}.name`);
    if (ch.description !== undefined) nonEmptyString(ch.description, `${cl}.description`);
    if (ch.placeholder !== undefined && typeof ch.placeholder !== 'boolean') fail(`${cl}.placeholder doit être un booléen`);
    if (ch.sha256 !== undefined && (typeof ch.sha256 !== 'string' || !SHA256.test(ch.sha256))) fail(`${cl}.sha256 doit être 64 caractères hexadécimaux minuscules`);
    if (ch.size_bytes !== undefined && (!Number.isInteger(ch.size_bytes) || ch.size_bytes <= 0)) fail(`${cl}.size_bytes doit être un entier > 0`);
    if (ch.tags !== undefined && (!Array.isArray(ch.tags) || ch.tags.some((t) => typeof t !== 'string' || !t.trim()))) fail(`${cl}.tags doit être un tableau de chaînes non vides`);
    if (ch.format !== undefined && !ASSET_FORMATS.includes(ch.format)) fail(`${cl}.format doit être l'un de ${ASSET_FORMATS.join(', ')} (reçu : ${JSON.stringify(ch.format)})`);

    // asset modulaire : au moins un champ parmi asset / glb / blend ; extension cohérente avec le format
    const cands = assetCandidates(ch);
    if (cands.length === 0) fail(`${cl} : aucun asset déclaré (champ "asset", "glb" ou "blend" requis — formats ${ASSET_FORMATS.map((f) => ASSET_EXT[f]).join(', ')})`);
    for (const { field, rel } of cands) {
      const allowedExts = field === 'asset' ? ['.blend', '.glb'] : [ASSET_EXT[field]];
      if (typeof rel !== 'string' || !nonEmptyString(rel, `${cl}.${field}`)) continue;
      if (!allowedExts.some((e) => rel.toLowerCase().endsWith(e))) {
        fail(`${cl}.${field} doit pointer vers un fichier ${allowedExts.join(' ou ')} : ${rel}`);
        continue;
      }
      checkAssetPath(rel, `${cl}.${field}`, CHARACTERS_ROOT, allowedExts.find((e) => rel.toLowerCase().endsWith(e)));
    }

    // bloc face_decal : pilote scripts/blender_apply_face.py
    if (exactKeys(ch.face_decal, ['object', 'uv_mapping', 'decal_contrast'], ['object', 'uv_mapping', 'decal_contrast'], `${cl}.face_decal`)) {
      nonEmptyString(ch.face_decal.object, `${cl}.face_decal.object`);
      if (!UV_MAPPINGS.includes(ch.face_decal.uv_mapping)) fail(`${cl}.face_decal.uv_mapping doit être l'un de ${UV_MAPPINGS.join(', ')} (reçu : ${JSON.stringify(ch.face_decal.uv_mapping)})`);
      if (typeof ch.face_decal.decal_contrast !== 'number' || !Number.isFinite(ch.face_decal.decal_contrast)
        || ch.face_decal.decal_contrast < CONTRAST_MIN || ch.face_decal.decal_contrast > CONTRAST_MAX) {
        fail(`${cl}.face_decal.decal_contrast doit être un nombre dans [${CONTRAST_MIN}, ${CONTRAST_MAX}] (reçu : ${JSON.stringify(ch.face_decal.decal_contrast)})`);
      }
    }
    if (typeof ch.default_face_id === 'string' && faces.size > 0 && !faces.has(ch.default_face_id)) {
      fail(`${cl}.default_face_id référence un visage inconnu : ${ch.default_face_id}`);
    }
    if (ch.faces !== undefined) {
      if (!Array.isArray(ch.faces) || ch.faces.length === 0) fail(`${cl}.faces doit être un tableau non vide`);
      else {
        for (const fid of ch.faces) {
          if (typeof fid !== 'string' || !faces.has(fid)) fail(`${cl}.faces référence un visage inconnu : ${JSON.stringify(fid)}`);
        }
      }
    }
    if (typeof ch.id === 'string') {
      if (characters.has(ch.id)) fail(`${cl}.id dupliqué : ${ch.id}`);
      else characters.set(ch.id, ch);
    }
  });

  // chemins assets (existence + intégrité) une fois les ids connus ; l'asset primaire porte sha256/size_bytes
  manifest.characters.forEach((ch, i) => {
    if (!isObject(ch)) return;
    const cl = `${label}.characters[${i}]`;
    const entry = characters.get(ch.id);
    if (!entry) return;
    const cands = assetCandidates(ch);
    const infos = {};
    let primary = null;
    for (const { field, rel } of cands) {
      const exts = field === 'asset' ? ['.blend', '.glb', '.blend'] : [ASSET_EXT[field]];
      const normRel = checkAssetPath(rel, `${cl}.${field}`, CHARACTERS_ROOT, exts.find((e) => typeof rel === 'string' && rel.toLowerCase().endsWith(e)) || exts[0]);
      if (!normRel) continue;
      const info = checkAssetFile(normRel, `${cl}.${field}`, checkFiles, primary ? undefined : ch.sha256, primary ? undefined : ch.size_bytes);
      infos[field] = info;
      if (!primary) {
        primary = info;
        entry.asset = info;
        entry.asset_field = field;
        entry.asset_rel = normRel;
        entry.asset_format = path.extname(normRel).slice(1).toLowerCase();
      }
    }
    entry.assets = infos;
  });

  // cohérence du chargement modulaire : repli déclaré existant + personnage de repli déclaré
  if (loader) {
    manifest._loader = loader;
    const fbId = loader.fallback_character_id;
    const fbCh = characters.get(fbId);
    if (!fbCh) fail(`${label}.asset_loader.fallback_character_id référence un personnage inconnu : ${fbId}`);
    else if (loader.fallback_asset && (!fbCh.assets || !Object.values(fbCh.assets).some((a) => a && a.exists && a.isFile))) {
      fail(`${label}.asset_loader.fallback_asset (${loader.fallback_rel}) ne correspond à aucun asset existant de ${fbId}`);
    }
  }

  // cohérence faces_manifest.rgba_mapping.by_character <-> characters_manifest
  const byChar = facesExtra.rgbaMapping && isObject(facesExtra.rgbaMapping.by_character) ? facesExtra.rgbaMapping.by_character : null;
  if (byChar) {
    for (const cid of Object.keys(byChar)) {
      if (!characters.has(cid)) fail(`faces_manifest.rgba_mapping.by_character référence un personnage inconnu (absent de characters_manifest) : ${cid}`);
    }
    for (const [cid, ch] of characters) {
      const entry = byChar[cid];
      if (!entry) {
        fail(`faces_manifest.rgba_mapping.by_character : entrée manquante pour le personnage ${cid} (mapping RGBA incomplet)`);
        continue;
      }
      if (Array.isArray(entry.faces) && Array.isArray(ch.faces) && JSON.stringify(entry.faces) !== JSON.stringify(ch.faces)) {
        fail(`faces_manifest.rgba_mapping.by_character.${cid}.faces (${JSON.stringify(entry.faces)}) ≠ characters_manifest.${cid}.faces (${JSON.stringify(ch.faces)})`);
      }
      if (entry.default_face_id !== ch.default_face_id) {
        fail(`faces_manifest.rgba_mapping.by_character.${cid}.default_face_id (${entry.default_face_id}) ≠ characters_manifest.${cid}.default_face_id (${ch.default_face_id})`);
      }
    }
  }
  return characters;
}

function validateBindings(manifest, characters, faces, checkFiles) {
  const label = 'scene_bindings';
  const out = { default: null, scenes: new Map(), declared: 0 };
  if (!exactKeys(manifest, ['manifest', 'version', 'description', 'default', 'scenes'], ['version', 'scenes'], label)) return out;
  if (manifest.manifest !== undefined && manifest.manifest !== 'scene_bindings') fail(`${label}.manifest doit valoir "scene_bindings"`);
  if (typeof manifest.version !== 'string' || !SEMVER.test(manifest.version)) fail(`${label}.version doit être un semver (x.y.z)`);
  if (manifest.description !== undefined) nonEmptyString(manifest.description, `${label}.description`);

  function checkRef(ref, rl, isDefault) {
    if (!exactKeys(ref, ['scene_id', 'character_id', 'face_id', 'camera_preset', 'anim'], isDefault ? ['character_id', 'face_id'] : ['scene_id', 'character_id', 'face_id'], rl)) return null;
    let ok = true;
    if (!isDefault) {
      if (!nonEmptyString(ref.scene_id, `${rl}.scene_id`, SCENE_ID_PATTERN)) ok = false;
    }
    if (!nonEmptyString(ref.character_id, `${rl}.character_id`, ID_PATTERN)) ok = false;
    if (!nonEmptyString(ref.face_id, `${rl}.face_id`, ID_PATTERN)) ok = false;
    if (ref.camera_preset !== undefined && ref.camera_preset !== null && !CAMERA_PRESETS.includes(ref.camera_preset)) {
      fail(`${rl}.camera_preset doit être l'un de ${CAMERA_PRESETS.join(', ')} (reçu : ${JSON.stringify(ref.camera_preset)})`);
      ok = false;
    }
    if (ref.anim !== undefined && ref.anim !== null && !ANIMATIONS.includes(ref.anim)) {
      fail(`${rl}.anim doit être l'un de ${ANIMATIONS.join(', ')} (reçu : ${JSON.stringify(ref.anim)})`);
      ok = false;
    }
    if (!ok) return null;
    const ch = characters.get(ref.character_id);
    const face = faces.get(ref.face_id);
    if (!ch) fail(`${rl}.character_id référence un personnage inconnu : ${ref.character_id}`);
    if (!face) fail(`${rl}.face_id référence un visage inconnu : ${ref.face_id}`);
    if (ch && face && face.mode !== undefined && face.mode !== 'RGBA') fail(`${rl}.face_id : le visage ${ref.face_id} n'est pas RGBA`);
    if (ch && ch.faces !== undefined && Array.isArray(ch.faces) && !ch.faces.includes(ref.face_id)) {
      warn(`${rl} : le visage ${ref.face_id} n'est pas listé dans characters_manifest[${ref.character_id}].faces`);
    }
    const assetRel = ch ? (ch.asset_rel || ch.blend || ch.asset || ch.glb || null) : null;
    const faceRel = face ? face.file : null;
    const assetOk = !!(ch && ch.asset && ch.asset.exists && ch.asset.isFile);
    const faceOk = !!(face && face.asset && face.asset.exists && face.asset.isFile);
    if (checkFiles && ch && !assetOk) fail(`${rl} : asset 3D manquant pour ${ref.character_id} : ${assetRel}`);
    if (checkFiles && face && !faceOk) fail(`${rl} : asset PNG manquant pour ${ref.face_id} : ${faceRel}`);
    return {
      scene_id: ref.scene_id ?? null, character_id: ref.character_id, face_id: ref.face_id,
      blend: assetRel, asset: assetRel, asset_format: ch ? (ch.asset_format || null) : null, blend_exists: assetOk, asset_exists: assetOk,
      face_file: faceRel, face_exists: faceOk,
      camera_preset: ref.camera_preset ?? null, anim: ref.anim ?? null,
      decal_object: ch && ch.face_decal ? ch.face_decal.object : null,
      uv_mapping: ch && ch.face_decal ? ch.face_decal.uv_mapping : null,
      decal_contrast: ch && ch.face_decal ? ch.face_decal.decal_contrast : null,
    };
  }

  const effective = (r, isDefault) => {
    const d = out.default;
    if (!r || isDefault || !d) return r;
    return {
      ...r,
      camera_preset: r.camera_preset ?? d.camera_preset ?? null,
      anim: r.anim ?? d.anim ?? null,
    };
  };

  if (manifest.default !== undefined) out.default = checkRef(manifest.default, `${label}.default`, true);
  if (!Array.isArray(manifest.scenes)) {
    fail(`${label}.scenes doit être un tableau`);
    return out;
  }
  if (manifest.scenes.length === 0) fail(`${label}.scenes ne doit pas être vide`);
  manifest.scenes.forEach((ref, i) => {
    const raw = checkRef(ref, `${label}.scenes[${i}]`, false);
    const r = effective(raw, false);
    if (!r) return;
    if (out.scenes.has(r.scene_id)) {
      fail(`${label}.scenes[${i}].scene_id dupliqué : ${r.scene_id}`);
      return;
    }
    out.scenes.set(r.scene_id, r);
  });
  out.declared = out.scenes.size;
  return out;
}

function main() {
  const parsed = parseArgs(process.argv.slice(2));
  if (parsed.help) {
    console.log('Usage: node scripts/validate-3d-assets.mjs [--characters <f>] [--faces <f>] [--bindings <f>] [--storyboard <f>] [--no-check-files] [--json]');
    process.exitCode = EXIT_OK;
    return;
  }
  if (parsed.usageError) {
    console.error(`Erreur : ${parsed.usageError}`);
    console.error('Usage: node scripts/validate-3d-assets.mjs [--characters <f>] [--faces <f>] [--bindings <f>] [--storyboard <f>] [--no-check-files] [--json]');
    process.exitCode = EXIT_USAGE;
    return;
  }
  const opts = parsed;
  const checkFiles = opts.checkFiles;

  const facesManifest = readJson(opts.faces, 'faces_manifest');
  const charactersManifest = readJson(opts.characters, 'characters_manifest');
  const bindingsManifest = readJson(opts.bindings, 'scene_bindings');

  const faces = facesManifest ? validateFacesManifest(facesManifest, checkFiles) : new Map();
  const characters = charactersManifest ? validateCharactersManifest(charactersManifest, faces, checkFiles) : new Map();
  const bindings = bindingsManifest ? validateBindings(bindingsManifest, characters, faces, checkFiles) : { default: null, scenes: new Map(), declared: 0 };

  // Scènes à vérifier : celles des liaisons, ou celles d'un storyboard (chaque scène doit être résolue)
  const resolved = [];
  let usingDefault = 0;
  let storyboardScenes = null;
  if (opts.storyboard) {
    const storyboard = readJson(opts.storyboard, 'storyboard');
    if (storyboard) {
      const scenes = Array.isArray(storyboard.scenes) ? storyboard.scenes : null;
      if (!scenes || scenes.length === 0) fail('storyboard.scenes doit être un tableau non vide');
      else {
        storyboardScenes = scenes.length;
        const seen = new Set();
        scenes.forEach((sc, i) => {
          const sid = sc && typeof sc.id === 'string' ? sc.id : null;
          if (!sid) {
            fail(`storyboard.scenes[${i}].id manquant`);
            return;
          }
          if (seen.has(sid)) fail(`storyboard.scenes[${i}].id dupliqué : ${sid}`);
          seen.add(sid);
          let ref = bindings.scenes.get(sid);
          let source = 'scene';
          if (!ref && bindings.default) {
            ref = bindings.default;
            source = 'default';
            usingDefault += 1;
          }
          if (!ref) {
            fail(`scène ${sid} : aucune référence character_id/face_id (ni liaison explicite ni bloc "default")`);
            return;
          }
          resolved.push({ ...ref, scene_id: sid, source });
        });
        for (const decl of bindings.scenes.keys()) {
          if (!seen.has(decl)) warn(`scene_bindings déclare ${decl} mais le storyboard ne contient pas cette scène`);
        }
      }
    }
  } else {
    for (const ref of bindings.scenes.values()) resolved.push({ ...ref, source: 'scene' });
    if (bindings.scenes.size === 0 && bindings.default) resolved.push({ ...bindings.default, source: 'default', scene_id: null });
  }

  const ok = errors.length === 0;
  const summary = {
    ok,
    errors,
    warnings,
    counts: {
      characters: characters.size,
      faces: faces.size,
      bindings_declared: bindings.declared,
      storyboard_scenes: storyboardScenes,
      resolved_scenes: resolved.length,
      using_default: usingDefault,
    },
    asset_loader: charactersManifest && charactersManifest._loader ? {
      formats: charactersManifest._loader.formats,
      fallback_character_id: charactersManifest._loader.fallback_character_id,
      fallback_asset: charactersManifest._loader.fallback_rel,
      fallback_exists: !!(charactersManifest._loader.fallback_asset && charactersManifest._loader.fallback_asset.exists && charactersManifest._loader.fallback_asset.isFile),
    } : null,
    characters: [...characters.values()].map((c) => ({
      id: c.id, name: c.name, blend: c.asset_rel, blend_exists: !!(c.asset && c.asset.exists && c.asset.isFile),
      asset: c.asset_rel, asset_field: c.asset_field || null, asset_format: c.asset_format || null,
      asset_exists: !!(c.asset && c.asset.exists && c.asset.isFile),
      default_face_id: c.default_face_id, face_decal: c.face_decal, placeholder: c.placeholder === true,
    })),
    faces: [...faces.values()].map((f) => ({ id: f.id, name: f.name, file: f.file, exists: !!(f.asset && f.asset.exists && f.asset.isFile), mode: f.mode, rgba: f.rgba, placeholder: f.placeholder === true })),
    rgba_mapping: facesExtra.rgbaMapping ? {
      color_type: facesExtra.rgbaMapping.color_type, channels: facesExtra.rgbaMapping.channels,
      bit_depth: facesExtra.rgbaMapping.bit_depth, alpha_mode: facesExtra.rgbaMapping.alpha_mode,
      by_character: facesExtra.rgbaMapping.by_character,
    } : null,
    resolved: resolved.map((r) => ({
      scene_id: r.scene_id, source: r.source, character_id: r.character_id, face_id: r.face_id,
      blend: r.blend, blend_exists: r.blend_exists, asset: r.asset ?? r.blend, asset_format: r.asset_format ?? null,
      face_file: r.face_file, face_exists: r.face_exists,
      camera_preset: r.camera_preset ?? null, anim: r.anim ?? null,
      decal_object: r.decal_object, uv_mapping: r.uv_mapping, decal_contrast: r.decal_contrast,
    })),
  };

  if (opts.json) {
    console.log(JSON.stringify(summary, null, 2));
  } else if (ok) {
    const def = usingDefault ? `, dont ${usingDefault} via default` : '';
    const sb = storyboardScenes !== null ? ` — storyboard : ${storyboardScenes} scène(s)` : '';
    console.log(`3D assets valid: ${characters.size} personnage(s), ${faces.size} visage(s), ${resolved.length} scène(s) résolue(s)${def}, ${bindings.declared} liaison(s) déclarée(s)${sb}.`);
    for (const r of resolved) {
      console.log(`  - ${r.scene_id ?? '(default)'} [${r.source}] → ${r.character_id} + ${r.face_id} | ${r.blend} | ${r.face_file} | FACE ${r.decal_object} uv=${r.uv_mapping} contraste=${r.decal_contrast} | caméra=${r.camera_preset ?? 'medium'} anim=${r.anim ?? 'none'}`);
    }
    for (const w of warnings) console.log(`  ⚠ ${w}`);
  } else {
    console.error(`3D assets invalid (${errors.length} erreur(s)):`);
    for (const e of errors) console.error(`- ${e}`);
    for (const w of warnings) console.error(`⚠ ${w}`);
  }
  process.exitCode = ok ? EXIT_OK : EXIT_INVALID;
}

main();
