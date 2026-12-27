#!/usr/bin/env python3
"""Applique un décalque de visage PNG RGBA sur l'objet FACE_DECAL d'un personnage .blend,
en rendu headless Blender, sans jamais réécrire le .blend ni le PNG source.

Exécution typique (headless) :
    blender -b --factory-startup --python-exit-code 3 --python scripts/blender_apply_face.py -- \
        --blend assets/characters/voxel_hero.blend \
        --face assets/faces/happy.png \
        --out /tmp/scene-00.png \
        --uv-mapping fit --decal-contrast 1.0

Le script peut aussi être lancé directement (`python3 scripts/blender_apply_face.py ...`) :
sans `bpy`, il se contente alors de signaler un repli explicite (code 3).

Contrat de sortie : une ligne `STUDIO_BLENDER_RESULT <json>` sur stdout, avec
`ok`, `fallback`, `reason` (si échec). Codes : 0 succès ; 3 dépendance/asset manquant
(repli) ; 5 erreur d'exécution (repli).

Ce que fait le script :
  1. charge le .blend du personnage (lecture seule, `save_mainfile` n'est jamais appelé) ;
  2. trouve l'objet `FACE_DECAL` (ou `--decal-object`) et son matériau ;
  3. construit un matériau à nœuds : UV → Mapping (`uv_mapping`) → Image PNG → (Bright/Contrast
     si `decal_contrast` ≠ 1.0) → Principled BSDF, alpha relié à l'alpha du PNG ;
  4. rend une image fixe à la résolution demandée (1080x1920 par défaut) vers `--out`.

`uv_mapping` :
  - `fit`     : aspect de l'image préservé, décalque entièrement contenu et centré dans le quad ;
  - `stretch` : l'image remplit tout le quad (aspect ignoré) ;
  - `cover`   : aspect préservé, le quad est entièrement couvert, débordements recadrés au centre.

`decal_contrast` : 1.0 = neutre ; 0.0 = gris moyen ; 2.0 = contraste doublé (borné [-100, 100]
pour le nœud Bright/Contrast de Blender). La valeur est appliquée dans le matériau, pas dans le PNG.

Les fichiers source (`.blend`, PNG) ne sont ouverts qu'en lecture : aucune sauvegarde.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

RESULT_PREFIX = "STUDIO_BLENDER_RESULT "
UV_MAPPINGS = ("fit", "stretch", "cover")
MIN_CONTRAST, MAX_CONTRAST = 0.0, 2.0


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
    p.add_argument("--blend", required=True, help="fichier .blend du personnage (lecture seule)")
    p.add_argument("--face", required=True, help="décalque PNG RGBA à appliquer")
    p.add_argument("--out", required=True, help="image PNG de sortie (rendu d'une scène)")
    p.add_argument("--character", default="", help="character_id (journal seulement)")
    p.add_argument("--face-id", default="", help="face_id (journal seulement)")
    p.add_argument("--uv-mapping", default="fit", choices=UV_MAPPINGS)
    p.add_argument("--decal-contrast", type=float, default=1.0)
    p.add_argument("--decal-object", default="FACE_DECAL")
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


def main() -> None:
    args = _parse_args(sys.argv)
    base = {
        "script": "blender_apply_face",
        "character_id": args.character or None,
        "face_id": args.face_id or None,
        "blend": str(args.blend),
        "face": str(args.face),
        "out": str(args.out),
        "decal_object": args.decal_object,
        "uv_mapping": args.uv_mapping,
        "decal_contrast": args.decal_contrast,
        "source_modified": False,
    }

    try:
        import bpy  # type: ignore
        from mathutils import Vector  # type: ignore
    except Exception as exc:  # lancé hors Blender : repli explicite vers le rendu actuel
        _fail(base, f"bpy indisponible (exécuter via `blender -b --python …`) : {type(exc).__name__}: {exc}", code=3)

    blend = Path(args.blend)
    face = Path(args.face)
    out = Path(args.out)
    if not blend.is_file():
        _fail(base, f"fichier .blend introuvable : {blend}", code=3, missing="blend")
    if not face.is_file():
        _fail(base, f"PNG de visage introuvable : {face}", code=3, missing="face")
    if not (MIN_CONTRAST <= args.decal_contrast <= MAX_CONTRAST):
        _fail(base, f"decal_contrast hors bornes [{MIN_CONTRAST}, {MAX_CONTRAST}] : {args.decal_contrast}", code=3)
    if args.width < 16 or args.height < 16:
        _fail(base, f"résolution invalide : {args.width}x{args.height}", code=3)

    try:
        # 1) chargement du .blend (jamais ré-enregistré)
        bpy.ops.wm.open_mainfile(filepath=str(blend))
        scene = bpy.context.scene

        # 2) objet FACE_DECAL
        decal = bpy.data.objects.get(args.decal_object)
        if decal is None or decal.type != "MESH":
            names = [o.name for o in bpy.data.objects]
            _fail(base, f"objet {args.decal_object} introuvable (ou non maillé) dans {blend.name} ; objets : {names}",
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

        # caméra : celle du .blend, sinon caméra frontale cadrée sur le personnage
        camera_created = False
        cam = scene.camera
        if cam is None:
            meshes = [o for o in bpy.data.objects if o.type == "MESH" and not o.name.upper().startswith("GROUND")]
            if not meshes:
                _fail(base, "aucune caméra dans le .blend et aucun maillage à cadrer", code=3)
            pts = [o.matrix_world @ Vector(corner) for o in meshes for corner in o.bound_box]
            min_x, max_x = min(p.x for p in pts), max(p.x for p in pts)
            min_z, max_z = min(p.z for p in pts), max(p.z for p in pts)
            min_y, max_y = min(p.y for p in pts), max(p.y for p in pts)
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

        # 4) moteur + résolution + rendu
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
            out_bytes=out.stat().st_size,
            source_modified=False,
        ), 0)
    except SystemExit:
        raise
    except Exception as exc:  # toute erreur inattendue → repli explicite, jamais de sauvegarde
        _fail(base, f"{type(exc).__name__}: {exc}", code=5)


if __name__ == "__main__":
    main()
