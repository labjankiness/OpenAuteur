"""Headless Blender script: camera-tracked depth + normal passes, optionally with a rigid-body sim.

Run by ``blender_3d_worker.py`` as::

    blender -b --factory-startup -P render_passes.py -- --out DIR --kind 3d|sim --frames N --fps F
            --width W --height H --camera "slow dolly in" --seed S

Passes are rendered with Cycles (1 sample) using emission-only override materials, so the
output does not depend on the compositor API (which changed in Blender 5.x):
``DIR/depth_####.png`` (near = white) and ``DIR/normal_####.png`` (camera-space, 0.5-centred).

Minimum Blender: 3.2 (``bpy.context.temp_override``, needed to bake the rigid-body cache headless).
Verified on 5.3. Avoids the APIs Blender 4.0 broke (operator context dicts, node-group interfaces,
Principled BSDF input names) and the 5.x compositor, so 4.x is expected to work but is untested.
"""

import argparse
import math
import random
import sys
from pathlib import Path

import bpy  # type: ignore[import-not-found]

MIN_BLENDER = (3, 2, 0)


def parse_args():
    argv = sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else []
    p = argparse.ArgumentParser()
    p.add_argument("--out", required=True)
    p.add_argument("--kind", choices=["3d", "sim"], default="3d")
    p.add_argument("--frames", type=int, default=48)
    p.add_argument("--fps", type=int, default=16)
    p.add_argument("--width", type=int, default=512)
    p.add_argument("--height", type=int, default=288)
    p.add_argument("--camera", default="static")
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--far", type=float, default=30.0)
    return p.parse_args(argv)


def reset_scene():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    return bpy.context.scene


def add_ground(size=40.0):
    bpy.ops.mesh.primitive_plane_add(size=size, location=(0, 0, 0))
    return bpy.context.active_object


def add_props(rng, count):
    objs = []
    adders = [bpy.ops.mesh.primitive_cube_add, bpy.ops.mesh.primitive_uv_sphere_add, bpy.ops.mesh.primitive_cylinder_add]
    for _ in range(count):
        adder = rng.choice(adders)
        adder(location=(rng.uniform(-4, 4), rng.uniform(-3, 5), rng.uniform(0.5, 2.5)))
        obj = bpy.context.active_object
        s = rng.uniform(0.4, 1.3)
        obj.scale = (s, s, s)
        obj.rotation_euler = (rng.uniform(0, math.pi), rng.uniform(0, math.pi), rng.uniform(0, math.pi))
        objs.append(obj)
    return objs


def setup_rigid_body(scene, ground, props, frames, rng):
    bpy.context.view_layer.objects.active = ground
    bpy.ops.rigidbody.world_add()
    scene.rigidbody_world.point_cache.frame_start = 1
    scene.rigidbody_world.point_cache.frame_end = frames
    ground.select_set(True)
    bpy.context.view_layer.objects.active = ground
    bpy.ops.rigidbody.object_add(type="PASSIVE")
    for obj in props:
        obj.location.z += rng.uniform(1.0, 3.5)  # drop from just above frame so short clips show impacts
        bpy.ops.object.select_all(action="DESELECT")
        obj.select_set(True)
        bpy.context.view_layer.objects.active = obj
        bpy.ops.rigidbody.object_add(type="ACTIVE")
        obj.rigid_body.mass = obj.scale[0] ** 3


def bake_simulation(scene, frames):
    """Bake the rigid-body cache before rendering.

    Headless Blender (verified on 5.3) does not advance an unbaked rigid-body world when frames
    are stepped or rendered, so the point cache is baked explicitly.
    """
    cache = scene.rigidbody_world.point_cache
    cache.frame_start = scene.frame_start
    cache.frame_end = frames
    with bpy.context.temp_override(scene=scene, point_cache=cache):
        bpy.ops.ptcache.bake(bake=True)
    scene.frame_set(scene.frame_start)


def setup_camera(scene, move, frames):
    target = bpy.data.objects.new("Target", None)
    scene.collection.objects.link(target)
    target.location = (0, 1, 0.8)
    rig = bpy.data.objects.new("Rig", None)
    scene.collection.objects.link(rig)

    cam_data = bpy.data.cameras.new("Camera")
    cam_data.lens = 35
    cam = bpy.data.objects.new("Camera", cam_data)
    scene.collection.objects.link(cam)
    cam.parent = rig
    scene.camera = cam
    track = cam.constraints.new(type="TRACK_TO")
    track.target = target
    track.track_axis = "TRACK_NEGATIVE_Z"
    track.up_axis = "UP_Y"

    move = move.lower()
    start, end = (0, -15, 5), (0, -15, 5)
    if "dolly in" in move or "push in" in move or "zoom in" in move:
        start, end = (0, -16, 4), (0, -8, 2.5)
    elif "dolly out" in move or "pull" in move or "zoom out" in move:
        start, end = (0, -8, 2.5), (0, -16, 4)
    elif "crane" in move or "rise" in move or "up" in move:
        start, end = (0, -14, 1.5), (0, -12, 8)
    elif "truck" in move or "pan" in move or "track" in move:
        start, end = (-6, -14, 3), (6, -14, 3)
    cam.location = start
    cam.keyframe_insert("location", frame=1)
    cam.location = end
    cam.keyframe_insert("location", frame=frames)
    if "orbit" in move:
        rig.rotation_euler = (0, 0, 0)
        rig.keyframe_insert("rotation_euler", frame=1)
        rig.rotation_euler = (0, 0, math.radians(-60 if "left" in move else 60))
        rig.keyframe_insert("rotation_euler", frame=frames)


def emission_material(name, build):
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    nodes, links = mat.node_tree.nodes, mat.node_tree.links
    nodes.clear()
    out = nodes.new("ShaderNodeOutputMaterial")
    emit = nodes.new("ShaderNodeEmission")
    links.new(emit.outputs["Emission"], out.inputs["Surface"])
    links.new(build(nodes, links), emit.inputs["Color"])
    return mat


def depth_material(far):
    def build(nodes, links):
        cam = nodes.new("ShaderNodeCameraData")
        rng = nodes.new("ShaderNodeMapRange")
        rng.inputs["From Min"].default_value = 0.0
        rng.inputs["From Max"].default_value = far
        rng.inputs["To Min"].default_value = 1.0  # near = white
        rng.inputs["To Max"].default_value = 0.0
        links.new(cam.outputs["View Z Depth"], rng.inputs["Value"])
        return rng.outputs["Result"]

    return emission_material("OA_Depth", build)


def normal_material():
    def build(nodes, links):
        geo = nodes.new("ShaderNodeNewGeometry")
        xf = nodes.new("ShaderNodeVectorTransform")
        xf.vector_type = "NORMAL"
        xf.convert_from = "WORLD"
        xf.convert_to = "CAMERA"
        mad = nodes.new("ShaderNodeVectorMath")
        mad.operation = "MULTIPLY_ADD"
        mad.inputs[1].default_value = (0.5, 0.5, 0.5)
        mad.inputs[2].default_value = (0.5, 0.5, 0.5)
        links.new(geo.outputs["Normal"], xf.inputs["Vector"])
        links.new(xf.outputs["Vector"], mad.inputs[0])
        return mad.outputs["Vector"]

    return emission_material("OA_Normal", build)


def assign(material):
    for obj in bpy.data.objects:
        if obj.type == "MESH":
            obj.data.materials.clear()
            obj.data.materials.append(material)


def configure_render(scene, args):
    scene.render.engine = "CYCLES"
    scene.cycles.samples = 1
    scene.cycles.use_denoising = False
    scene.render.resolution_x = args.width
    scene.render.resolution_y = args.height
    scene.render.resolution_percentage = 100
    scene.render.fps = args.fps
    scene.frame_start = 1
    scene.frame_end = args.frames
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGB"
    scene.view_settings.view_transform = "Standard"
    scene.render.film_transparent = False
    world = bpy.data.worlds.new("OA_World")
    world.use_nodes = True
    bg = world.node_tree.nodes.get("Background")
    if bg is not None:
        bg.inputs["Color"].default_value = (0, 0, 0, 1)
    scene.world = world


def render_pass(scene, out_dir, prefix):
    scene.render.filepath = str(out_dir / f"{prefix}_####")
    bpy.ops.render.render(animation=True)


def main():
    if tuple(bpy.app.version) < MIN_BLENDER:
        sys.stderr.write(
            f"OpenAuteur needs Blender {'.'.join(map(str, MIN_BLENDER))}+ for its 3D/sim passes; "
            f"found {bpy.app.version_string}." + "\n"
        )
        sys.exit(2)
    args = parse_args()
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    rng = random.Random(args.seed)

    scene = reset_scene()
    ground = add_ground()
    props = add_props(rng, 7 if args.kind == "sim" else 5)
    if args.kind == "sim":
        setup_rigid_body(scene, ground, props, args.frames, rng)
    setup_camera(scene, args.camera, args.frames)
    configure_render(scene, args)
    if args.kind == "sim":
        bake_simulation(scene, args.frames)

    assign(depth_material(args.far))
    render_pass(scene, out_dir, "depth")
    assign(normal_material())
    render_pass(scene, out_dir, "normal")
    print(f"OPENAUTEUR_PASSES_DONE {out_dir}")


main()
