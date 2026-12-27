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
const CONTRAST_MIN = 0.0;
const CONTRAST_MAX = 2.0;
const CHARACTERS_ROOT = 'assets/characters';
const FACES_ROOT = 'assets/faces';

const errors = [];
const warnings = [];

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
  if (!exactKeys(manifest, ['manifest', 'version', 'description', 'assets_root', 'format', 'color_mode', 'faces'], ['manifest', 'version', 'assets_root', 'faces'], label)) return faces;
  if (manifest.manifest !== 'faces_manifest') fail(`${label}.manifest doit valoir "faces_manifest"`);
  if (typeof manifest.version !== 'string' || !SEMVER.test(manifest.version)) fail(`${label}.version doit être un semver (x.y.z)`);
  if (manifest.assets_root !== FACES_ROOT) fail(`${label}.assets_root doit valoir "${FACES_ROOT}"`);
  if (manifest.format !== undefined && manifest.format !== 'PNG') fail(`${label}.format doit valoir "PNG"`);
  if (manifest.color_mode !== undefined && manifest.color_mode !== 'RGBA') fail(`${label}.color_mode doit valoir "RGBA"`);
  if (!Array.isArray(manifest.faces) || manifest.faces.length === 0) {
    fail(`${label}.faces doit être un tableau non vide`);
    return faces;
  }
  const keys = ['id', 'name', 'description', 'file', 'format', 'mode', 'placeholder', 'sha256', 'size_bytes', 'tags'];
  const required = ['id', 'name', 'file', 'mode'];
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
    const rel = checkAssetPath(face.file, `${fl}.file`, FACES_ROOT, '.png');
    const asset = rel ? checkAssetFile(rel, `${fl}.file`, checkFiles, face.sha256, face.size_bytes) : null;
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
  const keys = ['manifest', 'version', 'description', 'assets_root', 'decal_contract', 'characters'];
  if (!exactKeys(manifest, keys, ['manifest', 'version', 'assets_root', 'characters'], label)) return characters;
  if (manifest.manifest !== 'characters_manifest') fail(`${label}.manifest doit valoir "characters_manifest"`);
  if (manifest.version !== CHARACTERS_VERSION) fail(`${label}.version doit valoir "${CHARACTERS_VERSION}" (reçu : ${JSON.stringify(manifest.version)})`);
  if (manifest.assets_root !== CHARACTERS_ROOT) fail(`${label}.assets_root doit valoir "${CHARACTERS_ROOT}"`);
  if (manifest.decal_contract !== undefined) {
    const dc = manifest.decal_contract;
    if (exactKeys(dc, ['object_default', 'uv_mapping_modes', 'decal_contrast_range', 'decal_contrast_neutral', 'script'], [], `${label}.decal_contract`)) {
      if (dc.object_default !== undefined) nonEmptyString(dc.object_default, `${label}.decal_contract.object_default`);
      if (dc.uv_mapping_modes !== undefined && JSON.stringify(dc.uv_mapping_modes) !== JSON.stringify(UV_MAPPINGS)) {
        fail(`${label}.decal_contract.uv_mapping_modes doit valoir ${JSON.stringify(UV_MAPPINGS)}`);
      }
    }
  }
  if (!Array.isArray(manifest.characters) || manifest.characters.length === 0) {
    fail(`${label}.characters doit être un tableau non vide`);
    return characters;
  }
  const keysChar = ['id', 'name', 'description', 'placeholder', 'blend', 'size_bytes', 'sha256', 'default_face_id', 'faces', 'face_decal', 'tags'];
  const requiredChar = ['id', 'name', 'blend', 'default_face_id', 'face_decal'];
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
    checkAssetPath(ch.blend, `${cl}.blend`, CHARACTERS_ROOT, '.blend');

    // bloc face_decal (v1.1.0) : c'est lui qui pilote scripts/blender_apply_face.py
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

  // chemins assets (existence + intégrité) une fois les ids connus
  manifest.characters.forEach((ch, i) => {
    if (!isObject(ch)) return;
    const cl = `${label}.characters[${i}]`;
    if (typeof ch.blend === 'string') {
      const rel = checkAssetPath(ch.blend, `${cl}.blend`, CHARACTERS_ROOT, '.blend');
      if (rel && characters.has(ch.id)) characters.get(ch.id).asset = checkAssetFile(rel, `${cl}.blend`, checkFiles, ch.sha256, ch.size_bytes);
    }
  });
  return characters;
}

function validateBindings(manifest, characters, faces, checkFiles) {
  const label = 'scene_bindings';
  const out = { default: null, scenes: new Map(), declared: 0 };
  if (!exactKeys(manifest, ['manifest', 'version', 'description', 'default', 'scenes'], ['version', 'scenes'], label)) return out;
  if (manifest.manifest !== undefined && manifest.manifest !== 'scene_bindings') fail(`${label}.manifest doit valoir "scene_bindings"`);
  if (typeof manifest.version !== 'string' || !SEMVER.test(manifest.version)) fail(`${label}.version doit être un semver (x.y.z)`);
  if (manifest.description !== undefined) nonEmptyString(manifest.description, `${label}.description`);

  function checkRef(ref, rl) {
    if (!exactKeys(ref, ['scene_id', 'character_id', 'face_id'], rl.endsWith('.default') ? ['character_id', 'face_id'] : ['scene_id', 'character_id', 'face_id'], rl)) return null;
    let ok = true;
    if (!rl.endsWith('.default')) {
      if (!nonEmptyString(ref.scene_id, `${rl}.scene_id`, SCENE_ID_PATTERN)) ok = false;
    }
    if (!nonEmptyString(ref.character_id, `${rl}.character_id`, ID_PATTERN)) ok = false;
    if (!nonEmptyString(ref.face_id, `${rl}.face_id`, ID_PATTERN)) ok = false;
    if (!ok) return null;
    const ch = characters.get(ref.character_id);
    const face = faces.get(ref.face_id);
    if (!ch) fail(`${rl}.character_id référence un personnage inconnu : ${ref.character_id}`);
    if (!face) fail(`${rl}.face_id référence un visage inconnu : ${ref.face_id}`);
    if (ch && face && face.mode !== undefined && face.mode !== 'RGBA') fail(`${rl}.face_id : le visage ${ref.face_id} n'est pas RGBA`);
    if (ch && ch.faces !== undefined && Array.isArray(ch.faces) && !ch.faces.includes(ref.face_id)) {
      warn(`${rl} : le visage ${ref.face_id} n'est pas listé dans characters_manifest[${ref.character_id}].faces`);
    }
    const blendRel = ch ? ch.blend : null;
    const faceRel = face ? face.file : null;
    const blendOk = !!(ch && ch.asset && ch.asset.exists && ch.asset.isFile);
    const faceOk = !!(face && face.asset && face.asset.exists && face.asset.isFile);
    if (checkFiles && ch && !blendOk) fail(`${rl} : asset .blend manquant pour ${ref.character_id} : ${blendRel}`);
    if (checkFiles && face && !faceOk) fail(`${rl} : asset PNG manquant pour ${ref.face_id} : ${faceRel}`);
    return {
      scene_id: ref.scene_id ?? null, character_id: ref.character_id, face_id: ref.face_id,
      blend: blendRel, blend_exists: blendOk, face_file: faceRel, face_exists: faceOk,
      decal_object: ch && ch.face_decal ? ch.face_decal.object : null,
      uv_mapping: ch && ch.face_decal ? ch.face_decal.uv_mapping : null,
      decal_contrast: ch && ch.face_decal ? ch.face_decal.decal_contrast : null,
    };
  }

  if (manifest.default !== undefined) out.default = checkRef(manifest.default, `${label}.default`);
  if (!Array.isArray(manifest.scenes)) {
    fail(`${label}.scenes doit être un tableau`);
    return out;
  }
  if (manifest.scenes.length === 0) fail(`${label}.scenes ne doit pas être vide`);
  manifest.scenes.forEach((ref, i) => {
    const r = checkRef(ref, `${label}.scenes[${i}]`);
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
    characters: [...characters.values()].map((c) => ({
      id: c.id, name: c.name, blend: c.blend, blend_exists: !!(c.asset && c.asset.exists && c.asset.isFile),
      default_face_id: c.default_face_id, face_decal: c.face_decal, placeholder: c.placeholder === true,
    })),
    faces: [...faces.values()].map((f) => ({ id: f.id, name: f.name, file: f.file, exists: !!(f.asset && f.asset.exists && f.asset.isFile), mode: f.mode, placeholder: f.placeholder === true })),
    resolved: resolved.map((r) => ({
      scene_id: r.scene_id, source: r.source, character_id: r.character_id, face_id: r.face_id,
      blend: r.blend, blend_exists: r.blend_exists, face_file: r.face_file, face_exists: r.face_exists,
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
      console.log(`  - ${r.scene_id ?? '(default)'} [${r.source}] → ${r.character_id} + ${r.face_id} | ${r.blend} | ${r.face_file} | FACE ${r.decal_object} uv=${r.uv_mapping} contraste=${r.decal_contrast}`);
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
