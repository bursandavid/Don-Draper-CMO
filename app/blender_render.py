"""Runs inside Blender:  blender -b assets/base_scene.blend -P blender_render.py -- <job_id> [jobs_dir]

Draws every jobs/<job_id>/overlays/<name>/manifest.json as transparent PNGs.
Only bpy and the standard library may be imported here.

Anything else in the base .blend (accents, particles, lights) renders too. An
object camera named "BrandCam" in that file is kept; otherwise one is made.

    blender -b --factory-startup -P blender_render.py -- --make-base assets/base_scene.blend

Without the Blender app the same script runs on the bpy module:

    python blender_render.py -- --blend assets/base_scene.blend <job_id> [jobs_dir]
"""
import json
import math
import sys
from pathlib import Path

import bpy
from mathutils import Vector


def args_after_dashes():
    return sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []


def make_base(target: str):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    Path(target).parent.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=str(Path(target).resolve()))
    print(f"wrote {target}")


def plain_scene() -> bool:
    """True when the base .blend adds nothing of its own to the picture."""
    return not any(o.type != "CAMERA" and not o.hide_render for o in bpy.context.scene.objects)


def setup_scene(width: int, height: int, distance: float, flat: bool):
    scene = bpy.context.scene
    for engine in ("BLENDER_EEVEE", "BLENDER_EEVEE_NEXT"):
        try:
            scene.render.engine = engine
            break
        except TypeError:
            continue
    scene.render.resolution_x, scene.render.resolution_y = width, height
    scene.render.resolution_percentage = 100
    scene.render.film_transparent = True
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGBA"
    scene.render.dither_intensity = 0.0
    # Raw blends soft edges on the stored sRGB values, exactly like the fallback renderer.
    # With your own 3D content in the base scene, Standard keeps that content looking right
    # (glows in the artwork then read a little brighter).
    scene.view_settings.view_transform = "Raw" if flat else "Standard"
    scene.view_settings.look = "None"
    if hasattr(scene, "eevee"):
        scene.eevee.taa_render_samples = 8

    camera = bpy.data.objects.get("BrandCam")
    if camera is None:
        data = bpy.data.cameras.new("BrandCam")
        data.sensor_fit = "VERTICAL"
        data.angle_y = 2 * math.atan((height / 2) / distance)
        data.clip_end = distance * 10
        camera = bpy.data.objects.new("BrandCam", data)
        camera.location = Vector((0, 0, distance))
        scene.collection.objects.link(camera)
    scene.camera = camera
    return scene


def make_layer(name: str, png: Path, flat: bool):
    mesh = bpy.data.meshes.new(name)
    # vertices and loops are both TL, BL, BR, TR (counter-clockwise, facing the camera)
    mesh.from_pydata([(0, 0, 0)] * 4, [], [(0, 1, 2, 3)])
    uv = mesh.uv_layers.new(name="UVMap")
    for loop, corner_uv in zip(uv.data, [(0, 1), (0, 0), (1, 0), (1, 1)]):
        loop.uv = corner_uv

    material = bpy.data.materials.new(name)
    material.use_nodes = True
    if hasattr(material, "surface_render_method"):
        material.surface_render_method = "BLENDED"
    else:
        material.blend_method = "BLEND"
    nodes, links = material.node_tree.nodes, material.node_tree.links
    nodes.clear()
    texture = nodes.new("ShaderNodeTexImage")
    texture.image = bpy.data.images.load(str(png))
    texture.extension = "CLIP"
    if flat:
        texture.image.colorspace_settings.name = "Non-Color"
    opacity = nodes.new("ShaderNodeMath")
    opacity.operation = "MULTIPLY"
    emission = nodes.new("ShaderNodeEmission")
    clear = nodes.new("ShaderNodeBsdfTransparent")
    mix = nodes.new("ShaderNodeMixShader")
    output = nodes.new("ShaderNodeOutputMaterial")
    links.new(texture.outputs["Color"], emission.inputs["Color"])
    links.new(texture.outputs["Alpha"], opacity.inputs[0])
    links.new(opacity.outputs[0], mix.inputs[0])
    links.new(clear.outputs[0], mix.inputs[1])
    links.new(emission.outputs[0], mix.inputs[2])
    links.new(mix.outputs[0], output.inputs["Surface"])
    mesh.materials.append(material)

    obj = bpy.data.objects.new(name, mesh)
    bpy.context.scene.collection.objects.link(obj)
    return obj, opacity


def render_overlay(folder: Path):
    manifest = json.loads((folder / "manifest.json").read_text("utf-8"))
    flat = plain_scene()
    scene = setup_scene(*manifest["canvas"], manifest["camera_distance"], flat)
    layers = {l["name"]: make_layer(f"vz_{l['name']}", folder / l["png"], flat) for l in manifest["layers"]}
    for index, quads in enumerate(manifest["frames"]):
        for quad in quads:
            obj, opacity = layers[quad["name"]]
            tl, tr, br, bl = [(x, -y, z) for x, y, z in quad["corners"]]
            for vertex, position in zip(obj.data.vertices, (tl, bl, br, tr)):
                vertex.co = position
            obj.data.update()
            opacity.inputs[1].default_value = quad["alpha"]
            obj.hide_render = quad["alpha"] <= 0
        scene.render.filepath = str(folder / f"frame_{index:04d}.png")
        bpy.ops.render.render(write_still=True)
    for obj, _ in layers.values():
        bpy.data.objects.remove(obj, do_unlink=True)


def main():
    args = args_after_dashes()
    if not args:
        sys.exit("usage: blender -b <base.blend> -P blender_render.py -- <job_id> [jobs_dir]")
    if args[0] == "--make-base":
        make_base(args[1])
        return
    if args[0] == "--blend":  # the bpy module has no -b <file> option
        bpy.ops.wm.open_mainfile(filepath=str(Path(args[1]).resolve()))
        args = args[2:]
    jobs_dir = Path(args[1]) if len(args) > 1 else Path(__file__).resolve().parent / "jobs"
    overlays = jobs_dir.resolve() / args[0] / "overlays"
    folders = sorted(p.parent for p in overlays.glob("*/manifest.json"))
    if not folders:
        sys.exit(f"no overlay manifests under {overlays}")
    for folder in folders:
        render_overlay(folder)
    print(f"rendered {len(folders)} overlays")


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception:
        import traceback

        traceback.print_exc()
        sys.exit(1)  # Blender exits 0 on script errors unless told otherwise
