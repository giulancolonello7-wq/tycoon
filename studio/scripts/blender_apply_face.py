#!/usr/bin/env python3
"""Applique un décalque de visage PNG RGBA sur l'objet FACE_DECAL d'un personnage 3D,
en rendu headless Blender, sans jamais réécrire l'asset source (.blend/.glb) ni le PNG.

Exécution typique (headless) :
    blender -b --factory-startup --python-exit-code 3 --python scripts/blender_apply_face.py -- \
        --blend assets/characters/voxel_hero.blend \
        --face assets/faces/happy.png \
        --out /tmp/scene-00.png \
        --uv-mapping fit --decal-contrast 1.0 \
        --camera-preset medium --anim nod

Le script peut aussi être lancé directement (`python3 scripts/blender_apply_face.py ...`) :
sans `bpy`, il se contente alors de signaler un repli explicite (code 3).

Contrat de sortie : une ligne `STUDIO_BLENDER_RESULT <json>` sur stdout, avec
`ok`, `fallback`, `reason` (si échec). Codes : 0 succès ; 3 dépendance/asset manquant
(repli) ; 5 erreur d'exécution (repli).

Ce que fait le script :
  1. charge l'asset du personnage, en lecture seule : `.blend` (`open_mainfile`) ou
     `.glb`/`.gltf` (import glTF dans une scène vide ; lumières/monde par défaut ajoutés
     s'il n'y en a pas) ;
  2. trouve l'objet `FACE_DECAL` (ou `--decal-object`) et son matériau ;
  3. construit un matériau à nœuds : UV → Mapping (`uv_mapping`) → Image PNG → (Bright/Contrast
     si `decal_contrast` ≠ 1.0) → Principled BSDF, alpha relié à l'alpha du PNG ;
  4. applique le profil de scène : cadrage caméra (`camera_preset`) puis keyframes simples
     (`anim`) ;
  5. rend une image fixe (à la frame représentative de l'animation) vers `--out`.

`uv_mapping` :
  - `fit`     : aspect de l'image préservé, décalque entièrement contenu et centré dans le quad ;
  - `stretch` : l'image remplit tout le quad (aspect ignoré) ;
  - `cover`   : aspect préservé, le quad est entièrement couvert, débordements recadrés au centre.

`decal_contrast` : 1.0 = neutre ; 0.0 = gris moyen ; 2.0 = contraste doublé (borné [-100, 100]
pour le nœud Bright/Contrast de Blender). La valeur est appliquée dans le matériau, pas dans le PNG.

`camera_preset` :
  - `medium`   : caméra telle qu'autorisée dans l'asset (ou caméra de repli cadrée personnage) ;
  - `wide`     : recule la caméra pour montrer le personnage en pied avec de l'environnement ;
  - `close_up` : rapproche la caméra et vise le visage (FACE_DECAL, tête + épaules).

`anim` (keyframes posées sur 24 frames, 24 i/s ; l'image fixe est rendue à la frame
représentative de chaque animation, ou à `--frame`) :
  - `idle_bounce` : le personnage rebondit doucement sur place (translation Z) — frame 7 ;
  - `nod`         : la tête (HEAD*/CAP*/FACE_DECAL) hoche autour du centre du visage (rotation X) — frame 12 ;
  - `shake`       : le personnage tremble latéralement (translation X en oscillation amortie) — frame 13 ;
  - `zoom_in`     : la caméra avance vers sa cible (translation le long de l'axe caméra→cible) — frame 24.

Les fichiers source (.blend/.glb, PNG) ne sont ouverts qu'en lecture : aucune sauvegarde.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

RESULT_PREFIX = "STUDIO_BLENDER_RESULT "
UV_MAPPINGS = ("fit", "stretch", "cover")
CAMERA_PRESETS = ("wide", "medium", "close_up")
ANIMATIONS = ("none", "idle_bounce", "nod", "shake", "zoom_in")
ANIM_FRAMES = 24
ANIM_FPS = 24
# frame représentative rendue pour chaque animation (pose la plus lisible en image fixe)
ANIM_REPRESENTATIVE_FRAME = {"idle_bounce": 7, "nod": 12, "shake": 13, "zoom_in": 24}
# fraction de la hauteur d'image occupée par le sujet, par preset de caméra
PRESET_FILL = {"wide": 0.40, "close_up": 0.72}
MIN_CONTRAST, MAX_CONTRAST = 0.0, 2.0
ASSET_FORMATS = (".blend", ".glb", ".gltf")


def _emit(payload: dict, code: int) -> None:
    print(RESULT_PREFIX + json.dumps(payload, ensure_ascii=False))
    sys.stdout.flush()
    raise SystemExit(code)


def _parse_args(argv: list[str]) -> argparse.Namespace:
    if "--" in argv:
        argv = argv[argv.index("--") + 1:]
    else:
        argv = argv[1:]
    p = argparse.ArgumentParser(prog="blender_apply_face.py", add_help=True)
    p.add_argument("--blend", required=True, help="asset du personnage (.blend, .glb ou .gltf), lecture seule")
    p.add_argument("--face", required=True, help="décalque PNG RGBA à appliquer")
    p.add_argument("--out", required=True, help="image PNG de sortie (rendu d'une scène)")
    p.add_argument("--character", default="", help="character_id (journal seulement)")
    p.add_argument("--face-id", default="", help="face_id (journal seulement)")
    p.add_argument("--uv-mapping", default="fit", choices=UV_MAPPINGS)
    p.add_argument("--decal-contrast", type=float, default=1.0)
    p.add_argument("--decal-object", default="FACE_DECAL")
    p.add_argument("--camera-preset", default="medium", choices=CAMERA_PRESETS)
    p.add_argument("--anim", default="none", choices=ANIMATIONS)
    p.add_argument("--frame", type=int, default=0, help="frame à rendre (0 = frame représentative de l'animation)")
    p.add_argument("--width", type=int, default=1080)
    p.add_argument("--height", type=int, default=1920)
    p.add_argument("--samples", type=int, default=16)
    p.add_argument("--engine", default="cycles", choices=("cycles", "eevee"))
    return p.parse_args(argv)


def _fail(base: dict, reason: str, code: int = 5, **extra) -> None:
    payload = dict(base, ok=False, fallback=True, reason=reason, **extra)
    _emit(payload, code)


def _uv_transform(uv_mapping: str, img_w: int, img_h: int) -> tuple[float, float, float, float]:
    """Retourne (scale_x, scale_y, offset_x, offset_y) pour le nœud Mapping (out = in * scale + offset)."""
    aspect = (img_w / img_h) if img_h else 1.0
    if uv_mapping == "stretch":
        return 1.0, 1.0, 0.0, 0.0
    if uv_mapping == "fit":
        sx, sy = min(1.0, aspect), min(1.0, 1.0 / aspect)
    else:  # cover
        sx, sy = min(1.0, 1.0 / aspect), min(1.0, aspect)
    return sx, sy, 0.5 - 0.5 * sx, 0.5 - 0.5 * sy


def _bbox(objs, Vector):
    """Boîte englobante monde (min, max) d'une liste d'objets."""
    pts = [o.matrix_world @ Vector(corner) for o in objs for corner in o.bound_box]
    if not pts:
        return None
    mn = Vector((min(p.x for p in pts), min(p.y for p in pts), min(p.z for p in pts)))
    mx = Vector((max(p.x for p in pts), max(p.y for p in pts), max(p.z for p in pts)))
    return mn, mx


def _round3(v) -> list[float]:
    return [round(float(c), 4) for c in v]


def main() -> None:
    args = _parse_args(sys.argv)
    asset = Path(args.blend)
    face = Path(args.face)
    out = Path(args.out)
    suffix = asset.suffix.lower()
    base = {
        "script": "blender_apply_face",
        "character_id": args.character or None,
        "face_id": args.face_id or None,
        "blend": str(args.blend),
        "asset_format": suffix.lstrip(".") or None,
        "face": str(args.face),
        "out": str(args.out),
        "decal_object": args.decal_object,
        "uv_mapping": args.uv_mapping,
        "decal_contrast": args.decal_contrast,
        "camera_preset": args.camera_preset,
        "anim": args.anim,
        "source_modified": False,
    }

    try:
        import bpy  # type: ignore
        from mathutils import Vector  # type: ignore
    except Exception as exc:  # lancé hors Blender : repli explicite vers le rendu actuel
        _fail(base, f"bpy indisponible (exécuter via `blender -b --python …`) : {type(exc).__name__}: {exc}", code=3)

    if suffix not in ASSET_FORMATS:
        _fail(base, f"format d'asset non supporté : {asset.suffix or '(sans extension)'} (attendu : {', '.join(ASSET_FORMATS)})",
              code=3, missing="asset_format")
    if not asset.is_file():
        _fail(base, f"fichier de personnage introuvable : {asset}", code=3, missing="asset")
    if not face.is_file():
        _fail(base, f"PNG de visage introuvable : {face}", code=3, missing="face")
    if not (MIN_CONTRAST <= args.decal_contrast <= MAX_CONTRAST):
        _fail(base, f"decal_contrast hors bornes [{MIN_CONTRAST}, {MAX_CONTRAST}] : {args.decal_contrast}", code=3)
    if args.width < 16 or args.height < 16:
        _fail(base, f"résolution invalide : {args.width}x{args.height}", code=3)

    try:
        # 1) chargement de l'asset (lecture seule : jamais de save_mainfile / export)
        if suffix == ".blend":
            bpy.ops.wm.open_mainfile(filepath=str(asset))
            scene = bpy.context.scene
            gltf_added_lighting = False
        else:
            bpy.ops.wm.read_factory_settings(use_empty=True)
            try:
                bpy.ops.import_scene.gltf(filepath=str(asset))
            except Exception as exc:
                _fail(base, f"import glTF impossible ({asset.name}) : {type(exc).__name__}: {exc}", code=3, missing="asset")
            scene = bpy.context.scene
            gltf_added_lighting = False
            # asset GLB sans lumières/monde : éclairage studio par défaut pour un rendu lisible
            if scene.world is None:
                w = bpy.data.worlds.new("STUDIO_WORLD_FALLBACK")
                scene.world = w
                w.use_nodes = True
                bg = w.node_tree.nodes.get("Background")
                if bg is not None:
                    bg.inputs[0].default_value = (0.035, 0.06, 0.15, 1.0)
                    bg.inputs[1].default_value = 0.6
            if not any(o.type == "LIGHT" for o in bpy.data.objects):
                def _area(name, loc, rot, energy, size, color=(1.0, 1.0, 1.0)):
                    ld = bpy.data.lights.new(name, "AREA")
                    ld.energy = energy
                    ld.size = size
                    ld.color = color
                    ob = bpy.data.objects.new(name, ld)
                    scene.collection.objects.link(ob)
                    ob.location = loc
                    ob.rotation_euler = rot
                    return ob
                _area("STUDIO_KEY_LIGHT", (2.6, -4.2, 4.4), (math.radians(52), 0, math.radians(32)), 520, 3.2)
                _area("STUDIO_FILL_LIGHT", (-3.0, -3.2, 2.2), (math.radians(72), 0, math.radians(-42)), 160, 3.5, (0.75, 0.85, 1.0))
                gltf_added_lighting = True

        # 2) objet FACE_DECAL
        decal = bpy.data.objects.get(args.decal_object)
        if decal is None or decal.type != "MESH":
            names = [o.name for o in bpy.data.objects]
            _fail(base, f"objet {args.decal_object} introuvable (ou non maillé) dans {asset.name} ; objets : {names}",
                  code=3, missing="FACE_DECAL")

        # 3) image PNG RGBA (lecture seule)
        img = bpy.data.images.load(str(face), check_existing=False)
        img_w, img_h = int(img.size[0]), int(img.size[1])
        if img_w < 1 or img_h < 1:
            _fail(base, f"image illisible : {face.name}", code=3)
        if img.depth != 32:
            _fail(base, f"le décalque doit être un PNG RGBA (profondeur {img.depth} bits au lieu de 32) : {face.name}", code=3)
        img.alpha_mode = "STRAIGHT"

        # matériau du décalque
        if decal.data.materials and decal.data.materials[0] is not None:
            mat = decal.data.materials[0]
        else:
            mat = bpy.data.materials.new("FACE_DECAL_MAT")
            decal.data.materials.append(mat)
        mat.use_nodes = True
        nt = mat.node_tree
        nt.nodes.clear()

        n_out = nt.nodes.new("ShaderNodeOutputMaterial")
        n_bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
        n_uv = nt.nodes.new("ShaderNodeTexCoord")
        n_map = nt.nodes.new("ShaderNodeMapping")
        n_img = nt.nodes.new("ShaderNodeTexImage")
        n_out.location = (620, 0)
        n_bsdf.location = (320, 0)
        n_img.location = (-420, 0)
        n_map.location = (-660, 0)
        n_uv.location = (-880, 0)

        sx, sy, ox, oy = _uv_transform(args.uv_mapping, img_w, img_h)
        n_map.vector_type = "POINT"
        n_map.inputs["Location"].default_value = (ox, oy, 0.0)
        n_map.inputs["Scale"].default_value = (sx, sy, 1.0)
        n_img.image = img
        n_img.extension = "CLIP" if args.uv_mapping in ("fit", "cover") else "REPEAT"
        n_img.interpolation = "Linear"
        n_bsdf.inputs["Roughness"].default_value = 0.7
        for key in ("Specular IOR Level", "Specular"):
            if key in n_bsdf.inputs:
                try:
                    n_bsdf.inputs[key].default_value = 0.2
                except Exception:
                    pass
                break

        nt.links.new(n_uv.outputs["UV"], n_map.inputs["Vector"])
        nt.links.new(n_map.outputs["Vector"], n_img.inputs["Vector"])

        contrast_applied = 0.0
        if abs(args.decal_contrast - 1.0) > 1e-9:
            n_bc = nt.nodes.new("ShaderNodeBrightContrast")
            n_bc.location = (-120, 0)
            n_bc.inputs["Brightness"].default_value = 0.0
            contrast_applied = max(-100.0, min(100.0, (args.decal_contrast - 1.0) * 100.0))
            n_bc.inputs["Contrast"].default_value = contrast_applied
            nt.links.new(n_img.outputs["Color"], n_bc.inputs["Color"])
            nt.links.new(n_bc.outputs["Color"], n_bsdf.inputs["Base Color"])
        else:
            nt.links.new(n_img.outputs["Color"], n_bsdf.inputs["Base Color"])
        nt.links.new(n_img.outputs["Alpha"], n_bsdf.inputs["Alpha"])
        nt.links.new(n_bsdf.outputs["BSDF"], n_out.inputs["Surface"])
        # compatibilité EEVEE (selon version) ; sans effet sur Cycles
        for attr, val in (("surface_render_method", "DITHERED"), ("blend_method", "BLEND")):
            if hasattr(mat, attr):
                try:
                    setattr(mat, attr, val)
                except Exception:
                    pass

        # 4) caméra : celle de l'asset, sinon caméra frontale cadrée sur le personnage
        bpy.context.view_layer.update()
        camera_created = False
        cam = scene.camera
        char_meshes = [o for o in bpy.data.objects if o.type == "MESH" and not o.name.upper().startswith("GROUND")]
        if not char_meshes:
            _fail(base, "aucun maillage de personnage dans l'asset (hors GROUND)", code=3)
        if cam is None:
            box = _bbox(char_meshes, Vector)
            min_x, max_x = box[0].x, box[1].x
            min_z, max_z = box[0].z, box[1].z
            min_y, max_y = box[0].y, box[1].y
            cx, cz = (min_x + max_x) / 2.0, (min_z + max_z) / 2.0
            cam_data = bpy.data.cameras.new("STUDIO_CAMERA_FALLBACK")
            cam_data.lens = 50.0
            cam = bpy.data.objects.new("STUDIO_CAMERA_FALLBACK", cam_data)
            scene.collection.objects.link(cam)
            # portrait : en sensor_fit AUTO, la largeur capteur (36 mm) s'applique au grand côté (hauteur)
            vfov = 2.0 * math.atan((cam_data.sensor_width / 2.0) / cam_data.lens)
            dist = ((max_z - min_z) * 0.70) / max(1e-4, math.tan(vfov / 2.0)) + (max_y - min_y)
            cam.location = (cx, min_y - dist, cz)
            cam.rotation_euler = (math.radians(90.0), 0.0, 0.0)
            scene.camera = cam
            camera_created = True
        bpy.context.view_layer.update()

        # 4a) profil caméra : wide / medium / close_up
        def _look_from(loc, target):
            direction = (target - loc)
            if direction.length < 1e-6:
                return
            cam.location = loc
            cam.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()

        char_box = _bbox(char_meshes, Vector)
        c_min, c_max = char_box
        char_center = (c_min + c_max) * 0.5
        char_h = max(1e-4, c_max.z - c_min.z)
        char_depth = max(1e-4, c_max.y - c_min.y)

        decal_box = _bbox([decal], Vector)
        d_min, d_max = decal_box
        decal_center = (d_min + d_max) * 0.5
        decal_h = max(1e-4, d_max.z - d_min.z)

        cam_info = {"preset": args.camera_preset, "changed": False}
        if args.camera_preset != "medium":
            lens = float(cam.data.lens) if cam.data else 50.0
            sensor = float(cam.data.sensor_width) if cam.data else 36.0
            # portrait (sensor_fit AUTO) : la largeur capteur s'applique au grand côté = hauteur
            tan_half = (sensor / 2.0) / max(1e-4, lens)
            if args.camera_preset == "wide":
                target = Vector((char_center.x, char_center.y, c_min.z + char_h * 0.46))
                dist = (char_h / (2.0 * tan_half * PRESET_FILL["wide"])) + char_depth * 0.5
                horiz = Vector((cam.location.x - target.x, cam.location.y - target.y, 0.0))
                if horiz.length < 1e-6:
                    horiz = Vector((0.0, -1.0, 0.0))
                horiz.normalize()
                loc = target + horiz * dist + Vector((0.0, 0.0, char_h * 0.10))
            else:  # close_up : vise le centre du visage (FACE_DECAL)
                target = Vector((decal_center.x, decal_center.y, decal_center.z))
                dist = (decal_h * 2.0 / (2.0 * tan_half * PRESET_FILL["close_up"])) + 0.05
                horiz = Vector((cam.location.x - target.x, cam.location.y - target.y, 0.0))
                if horiz.length < 1e-6:
                    horiz = Vector((0.0, -1.0, 0.0))
                horiz.normalize()
                loc = target + horiz * dist + Vector((0.0, 0.0, decal_h * 0.06))
            _look_from(loc, target)
            cam_info = {
                "preset": args.camera_preset, "changed": True,
                "target": _round3(target), "distance": round(dist, 4),
                "location": _round3(cam.location), "lens": round(lens, 2),
            }
        else:
            target = Vector((char_center.x, char_center.y, char_center.z))
            cam_info = {
                "preset": "medium", "changed": False,
                "target": _round3(target), "lens": round(float(cam.data.lens), 2) if cam.data else 50.0,
                "location": _round3(cam.location),
                "distance": round((cam.location - target).length, 4),
            }
        bpy.context.view_layer.update()

        # 4b) keyframes simples (24 frames, 24 i/s) ; rendu à la frame représentative
        anim_applied = False
        anim_keyframes = 0
        animated: list[str] = []
        render_frame = int(args.frame) if args.frame > 0 else 1

        def _new_empty(name, loc):
            e = bpy.data.objects.new(name, None)
            e.empty_display_size = 0.2
            e.location = loc
            scene.collection.objects.link(e)
            bpy.context.view_layer.update()
            return e

        def _parent_keep(ob, parent):
            mw = ob.matrix_world.copy()
            ob.parent = parent
            ob.matrix_parent_inverse = parent.matrix_world.inverted()
            ob.matrix_world = mw

        def _insert(ob, data_path, frame):
            ob.keyframe_insert(data_path=data_path, frame=frame)

        if args.anim != "none":
            scene.frame_start = 1
            scene.frame_end = ANIM_FRAMES
            scene.render.fps = ANIM_FPS
            scene.frame_set(1)
            render_frame = int(args.frame) if args.frame > 0 else ANIM_REPRESENTATIVE_FRAME.get(args.anim, 1)

            if args.anim in ("idle_bounce", "shake"):
                root = _new_empty("STUDIO_ANIM_ROOT", (0.0, 0.0, 0.0))
                for ob in char_meshes:
                    _parent_keep(ob, root)
                bpy.context.view_layer.update()
                if args.anim == "idle_bounce":
                    amp = max(0.03, 0.042 * char_h)
                    keys = [(1, 0.0), (7, amp), (13, 0.0), (19, amp * 0.55), (24, 0.0)]
                    for frame, dz in keys:
                        root.location = (0.0, 0.0, dz)
                        _insert(root, "location", frame)
                        anim_keyframes += 1
                else:  # shake
                    amp_x = max(0.08, 0.085 * (c_max.x - c_min.x))
                    keys = [(1, 0.0), (4, -amp_x), (7, amp_x), (10, -amp_x * 0.8), (13, amp_x * 0.8),
                            (16, -amp_x * 0.45), (20, amp_x * 0.3), (24, 0.0)]
                    for frame, dx in keys:
                        root.location = (dx, 0.0, 0.0)
                        _insert(root, "location", frame)
                        anim_keyframes += 1
                animated = [root.name]
                scene.frame_set(render_frame)
                anim_applied = True

            elif args.anim == "nod":
                head_objs = [o for o in char_meshes
                             if o is decal or o.name.upper().startswith("HEAD") or o.name.upper().startswith("CAP")]
                if not head_objs:
                    head_objs = [decal]
                pivot = _new_empty("STUDIO_ANIM_HEAD_PIVOT", (decal_center.x, decal_center.y, decal_center.z))
                for ob in head_objs:
                    _parent_keep(ob, pivot)
                bpy.context.view_layer.update()
                keys = [(1, 0.0), (6, math.radians(7.0)), (12, math.radians(16.0)), (18, math.radians(-4.0)), (24, 0.0)]
                for frame, rx in keys:
                    pivot.rotation_euler = (rx, 0.0, 0.0)
                    _insert(pivot, "rotation_euler", frame)
                    anim_keyframes += 1
                animated = [pivot.name] + [o.name for o in head_objs]
                scene.frame_set(render_frame)
                anim_applied = True

            elif args.anim == "zoom_in":
                base_loc = cam.location.copy()
                direction = (base_loc - target)
                base_dist = max(1e-4, direction.length)
                axis = direction / base_dist
                keys = [(1, 1.60), (12, 1.0), (24, 0.62)]
                for frame, factor in keys:
                    cam.location = target + axis * (base_dist * factor)
                    _insert(cam, "location", frame)
                    anim_keyframes += 1
                animated = [cam.name]
                scene.frame_set(render_frame)
                anim_applied = True

            bpy.context.view_layer.update()

        # 5) moteur + résolution + rendu
        engine_used = None
        errors = []
        wanted = ["CYCLES", "BLENDER_EEVEE"] if args.engine == "cycles" else ["BLENDER_EEVEE", "CYCLES"]
        for eng in wanted:
            try:
                scene.render.engine = eng
                if eng == "CYCLES":
                    scene.cycles.device = "CPU"
                    scene.cycles.samples = max(1, int(args.samples))
                    try:
                        scene.cycles.use_denoising = False
                    except Exception:
                        pass
                engine_used = eng
                break
            except Exception as exc:  # pragma: no cover
                errors.append(f"{eng}: {type(exc).__name__}: {exc}")
        if engine_used is None:
            _fail(base, "aucun moteur de rendu disponible : " + " | ".join(errors), code=5)

        scene.render.resolution_x = int(args.width)
        scene.render.resolution_y = int(args.height)
        scene.render.resolution_percentage = 100
        scene.render.image_settings.file_format = "PNG"
        scene.render.image_settings.color_mode = "RGB"
        scene.frame_set(render_frame)
        out.parent.mkdir(parents=True, exist_ok=True)
        scene.render.filepath = str(out)
        bpy.ops.render.render(write_still=True)

        if not out.is_file() or out.stat().st_size <= 0:
            _fail(base, f"rendu Blender terminé mais fichier de sortie absent : {out}", code=5)

        _emit(dict(
            base, ok=True, fallback=False,
            blender_version=bpy.app.version_string,
            engine=engine_used, samples=int(args.samples) if engine_used == "CYCLES" else None,
            resolution=[int(args.width), int(args.height)],
            image_size=[img_w, img_h], image_rgba=True,
            uv_scale=[round(sx, 6), round(sy, 6)], uv_offset=[round(ox, 6), round(oy, 6)],
            bright_contrast_input=contrast_applied,
            camera=cam.name, camera_created=camera_created,
            camera_lens=round(float(cam.data.lens), 2) if cam.data else None,
            camera_location=_round3(cam.location),
            camera_preset_applied=True, camera_preset_info=cam_info,
            anim_applied=anim_applied, anim_frame=render_frame, anim_frames=ANIM_FRAMES,
            anim_keyframes=anim_keyframes, animated=animated,
            gltf_added_lighting=gltf_added_lighting,
            out_bytes=out.stat().st_size,
            source_modified=False,
        ), 0)
    except SystemExit:
        raise
    except Exception as exc:  # toute erreur inattendue → repli explicite, jamais de sauvegarde
        _fail(base, f"{type(exc).__name__}: {exc}", code=5)


if __name__ == "__main__":
    main()
