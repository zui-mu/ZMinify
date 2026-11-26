"""Build the original ZMinify chair in an isolated headless Blender session."""

import argparse
import hashlib
import json
import math
import struct
import sys
from pathlib import Path

import bmesh
import bpy
from mathutils import Vector
from mathutils.bvhtree import BVHTree


def signed_power(value, exponent):
    return math.copysign(abs(value) ** exponent, value)


def ring_surface(rings, first_center, last_center):
    vertices = [point for ring in rings for point in ring]
    width = len(rings[0])
    faces = []
    for row in range(len(rings) - 1):
        for i in range(width):
            a = row * width + i
            b = row * width + (i + 1) % width
            faces.extend(((a, b, a + width), (b, b + width, a + width)))
    first_cap = len(vertices)
    last_cap = first_cap + 1
    vertices.extend((first_center, last_center))
    last = (len(rings) - 1) * width
    for i in range(width):
        following = (i + 1) % width
        faces.extend(((first_cap, following, i), (last_cap, last + i, last + following)))
    return vertices, faces


def samples(count):
    return (math.tau * i / count for i in range(count))


def seat_shape():
    top_radii = (
        0.07, 0.13, 0.20, 0.28, 0.37, 0.46, 0.55, 0.64, 0.73, 0.81,
        0.88, 0.93, 0.97,
    )
    top = [(r, 0.472 + 0.019 * r**2) for r in top_radii]
    shoulder = [(0.988, 0.488), (1.0, 0.480), (1.0, 0.451), (0.98, 0.439), (0.94, 0.435)]
    bottom = [(r, 0.432 + 0.003 * r**2) for r in reversed(top_radii[:-1])]
    rings = []
    for radius, level in top + shoulder + bottom:
        ring = []
        for angle in samples(96):
            x = 0.258 * radius * signed_power(math.cos(angle), 0.48)
            y = 0.234 * radius * signed_power(math.sin(angle), 0.48) + 0.012
            # A shallow central dish and slightly eased front edge.
            z = level - 0.003 * math.exp(-(x / 0.16) ** 2) * (max(0.0, y) / 0.246) ** 2
            ring.append((x, y, z))
        rings.append(ring)
    return ring_surface(rings, (0.0, 0.012, 0.472), (0.0, 0.012, 0.432))


def back_y(x, z):
    return -0.194 - 0.25 * (z - 0.449) + 0.040 * (x / 0.247) ** 2


def back_shape():
    radii = (0.07, 0.14, 0.22, 0.31, 0.42, 0.53, 0.64, 0.74, 0.83, 0.9, 0.95, 0.98)
    front = [(r, 0.019) for r in radii]
    shoulder = [(0.992, 0.014), (1.0, 0.005), (1.0, -0.008), (0.99, -0.017)]
    rear = [(r, -0.020) for r in reversed(radii)]
    rings = []
    for radius, depth in front + shoulder + rear:
        ring = []
        for angle in samples(96):
            z = 0.690 + 0.253 * radius * signed_power(math.sin(angle), 0.52)
            tapered_width = 0.247 * (0.87 + 0.13 * (z - 0.409) / 0.534)
            x = tapered_width * radius * signed_power(math.cos(angle), 0.52)
            ring.append((x, back_y(x, z) + depth, z))
        rings.append(ring)
    center_depth = back_y(0.0, 0.690)
    return ring_surface(rings, (0.0, center_depth + 0.019, 0.690), (0.0, center_depth - 0.020, 0.690))


def bezier(points, t):
    a, b, c, d = points
    u = 1.0 - t
    point = a * u**3 + b * (3 * t * u**2) + c * (3 * t**2 * u) + d * t**3
    tangent = (b - a) * (3 * u**2) + (c - b) * (6 * u * t) + (d - c) * (3 * t**2)
    return point, tangent.normalized()


def arm_shape(side):
    segments = (
        ((0.207, -0.231, 0.706), (0.252, -0.148, 0.729), (0.279, 0.078, 0.728), (0.252, 0.168, 0.663)),
        ((0.252, 0.168, 0.663), (0.231, 0.238, 0.612), (0.202, 0.218, 0.509), (0.175, 0.176, 0.448)),
    )
    rings = []
    centers = []
    for index, controls in enumerate(segments):
        controls = [Vector((side * x, y, z)) for x, y, z in controls]
        intervals = 66 if index == 0 else 46
        for step in range(1 if index else 0, intervals + 1):
            center, tangent = bezier(controls, step / intervals)
            across = Vector((1.0, 0.0, 0.0))
            across = (across - tangent * across.dot(tangent)).normalized()
            above = tangent.cross(across).normalized()
            station = len(centers) / 112
            width = 0.020 + 0.007 * math.sin(math.pi * station) ** 2
            thickness = 0.020 + 0.004 * math.sin(math.pi * station)
            rings.append([
                center + across * (width * signed_power(math.cos(a), 0.76))
                + above * (thickness * signed_power(math.sin(a), 0.76))
                for a in samples(40)
            ])
            centers.append(center)
    return ring_surface(rings, centers[0], centers[-1])


def leg_shape(side, front):
    def center(t):
        y_at_top = 0.153 if front else -0.157
        splay = 0.063 if front else -0.079
        return Vector((side * (0.17 + 0.043 * (1 - t) ** 1.16), y_at_top + splay * (1 - t) ** 1.12, t * 0.464))

    heights = [0.0, 0.003, 0.008] + [0.016 + 0.964 * i / 35 for i in range(36)] + [1.0]
    rings = []
    for t in heights:
        radius = (0.018 + 0.011 * t) * (0.82 if t == 0 else 0.96 if t == 0.003 else 1.0)
        offset = center(t)
        rings.append([
            offset + Vector((radius * signed_power(math.cos(a), 0.68),
                             0.95 * radius * signed_power(math.sin(a), 0.68), 0.0))
            for a in samples(32)
        ])
    return ring_surface(rings, center(0.0), center(1.0))


def make_mesh(name, vertices, faces, collection, material):
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(vertices, [], faces)
    if mesh.validate():
        raise ValueError(f"{name}: Blender found invalid mesh data")
    bm = bmesh.new()
    try:
        bm.from_mesh(mesh)
        bmesh.ops.recalc_face_normals(bm, faces=list(bm.faces))
        if any(not edge.is_manifold or not edge.is_contiguous for edge in bm.edges):
            raise ValueError(f"{name}: expected a consistently wound closed shell")
        if any(face.calc_area() <= 1e-12 for face in bm.faces) or bm.calc_volume(signed=True) <= 0:
            raise ValueError(f"{name}: degenerate face or inward winding")
        if len(bm.verts) - len(bm.edges) + len(bm.faces) != 2:
            raise ValueError(f"{name}: expected one genus-zero shell")
        bm.to_mesh(mesh)
    finally:
        bm.free()
    obj = bpy.data.objects.new(name, mesh)
    collection.objects.link(obj)
    mesh.materials.append(material)
    for face in mesh.polygons:
        face.use_smooth = True
    mesh.update()
    return obj


def export_ply(obj, path):
    vertices = [tuple(vertex.co) for vertex in obj.data.vertices]
    faces = [tuple(face.vertices) for face in obj.data.polygons]
    header = (
        "ply\nformat binary_little_endian 1.0\n"
        f"element vertex {len(vertices)}\nproperty float x\nproperty float y\nproperty float z\n"
        f"element face {len(faces)}\nproperty list uchar int vertex_indices\nend_header\n"
    ).encode("ascii")
    with path.open("wb") as handle:
        handle.write(header)
        for vertex in vertices:
            handle.write(struct.pack("<3f", *vertex))
        for face in faces:
            handle.write(struct.pack("<B3i", 3, *face))
    on_disk = path.read_bytes()
    offset = len(header) + 12 * len(vertices)
    if (list(struct.iter_unpack("<3f", on_disk[len(header):offset])) != vertices
            or [face[1:] for face in struct.iter_unpack("<B3i", on_disk[offset:])] != faces):
        raise ValueError(f"{path.name}: geometry changed on readback")
    return {
        "file": path.name,
        "vertices": len(vertices),
        "triangles": len(faces),
        "bounds_min_m": [min(v[a] for v in vertices) for a in range(3)],
        "bounds_max_m": [max(v[a] for v in vertices) for a in range(3)],
        "sha256": hashlib.sha256(on_disk).hexdigest(),
    }


def check_joints(parts):
    trees = {}
    for name, obj in parts.items():
        vertices = [vertex.co for vertex in obj.data.vertices]
        faces = [tuple(face.vertices) for face in obj.data.polygons]
        trees[name] = BVHTree.FromPolygons(vertices, faces, all_triangles=True)
    joints = [("seat", "back")]
    joints += [("seat", name) for name in parts if name.startswith("leg_")]
    joints += [(anchor, name) for name in ("arm_left", "arm_right") for anchor in ("seat", "back")]
    for first, second in joints:
        if not trees[first].overlap(trees[second]):
            raise ValueError(f"Missing assembly contact: {first} / {second}")
    return joints


def flat_material(name, color, roughness):
    material = bpy.data.materials.new(name)
    material.diffuse_color = (*color, 1)
    shader = material.node_tree.nodes.get("Principled BSDF")
    shader.inputs["Base Color"].default_value = (*color, 1)
    shader.inputs["Roughness"].default_value = roughness
    return material


def aim(obj, target):
    obj.rotation_euler = (Vector(target) - obj.location).to_track_quat("-Z", "Y").to_euler()


def setup_preview(scene):
    studio = bpy.data.collections.new("Preview studio")
    scene.collection.children.link(studio)
    floor_data = bpy.data.meshes.new("Backdrop")
    floor_data.from_pydata([(-30, -30, -0.001), (30, -30, -0.001), (30, 30, -0.001), (-30, 30, -0.001)],
                           [], [(0, 1, 2, 3)])
    floor = bpy.data.objects.new("Backdrop", floor_data)
    studio.objects.link(floor)
    floor.data.materials.append(flat_material("Warm stone", (0.32, 0.36, 0.34), 0.88))
    camera_data = bpy.data.cameras.new("Chair preview")
    camera = bpy.data.objects.new("Chair preview", camera_data)
    studio.objects.link(camera)
    camera.location = (1.3, 1.85, 1.23)
    aim(camera, (0.0, -0.03, 0.465))
    camera_data.type = "ORTHO"
    camera_data.ortho_scale = 1.35
    scene.camera = camera
    for name, position, energy, size in (
        ("Key", (1.7, 0.7, 2.4), 210, 2.0),
        ("Fill", (-1.2, 1.2, 1.5), 105, 1.7),
        ("Rim", (-0.1, -1.6, 2.1), 170, 1.35),
    ):
        light_data = bpy.data.lights.new(name, "AREA")
        lamp = bpy.data.objects.new(name, light_data)
        studio.objects.link(lamp)
        lamp.location = position
        light_data.energy = energy
        light_data.size = size
        aim(lamp, (0.0, 0.0, 0.46))
    scene.world.color = (0.18, 0.18, 0.18)
    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    scene.cycles.samples = 32
    scene.cycles.use_denoising = True
    scene.render.resolution_x = 960
    scene.render.resolution_y = 896
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"
    for obj in studio.objects:
        obj.hide_set(True)
    for screen in bpy.data.screens:
        for area in screen.areas:
            if area.type == "VIEW_3D":
                region = area.spaces.active.region_3d
                region.view_location = (0.0, -0.03, 0.465)
                region.view_distance = 1.65
                region.view_rotation = camera.rotation_euler.to_quaternion()
                region.view_perspective = "ORTHO"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--audit-tools", type=Path)
    parser.add_argument("--no-render", action="store_true")
    args = parser.parse_args(sys.argv[sys.argv.index("--") + 1:])
    if not bpy.app.background or bpy.data.filepath:
        raise RuntimeError("Start an empty headless Blender session with --factory-startup")
    output = args.out.resolve()
    output.mkdir(parents=True, exist_ok=True)
    for obj in list(bpy.data.objects):
        bpy.data.objects.remove(obj, do_unlink=True)
    scene = bpy.context.scene
    scene.unit_settings.system = "METRIC"
    chair = bpy.data.collections.new("ZMinify chair")
    scene.collection.children.link(chair)
    wood = flat_material("Oiled walnut", (0.25, 0.108, 0.052), 0.35)
    panel = flat_material("Oiled walnut panels", (0.302, 0.139, 0.070), 0.40)
    geometry = {
        "back": back_shape(),
        "seat": seat_shape(),
        "arm_left": arm_shape(-1),
        "arm_right": arm_shape(1),
        "leg_front_left": leg_shape(-1, True),
        "leg_front_right": leg_shape(1, True),
        "leg_rear_left": leg_shape(-1, False),
        "leg_rear_right": leg_shape(1, False),
    }
    parts = {
        name: make_mesh(name, vertices, faces, chair, panel if name in ("back", "seat") else wood)
        for name, (vertices, faces) in geometry.items()
    }
    contacts = check_joints(parts)
    audit = None
    if args.audit_tools:
        sys.path.append(str(args.audit_tools.resolve()))
        import bx_audit
        audit = bx_audit.deliverable(list(parts.values()), profile="render")
        if not audit["pass"]:
            raise ValueError(json.dumps(audit["errors"], ensure_ascii=False))
    written = {name: export_ply(obj, output / f"{name}.ply") for name, obj in parts.items()}
    manifest = {
        "asset_id": "zminify_bentwood_v1",
        "source": "Original procedural model generated in this project, no external mesh or texture",
        "unit": "m",
        "front": "+Y",
        "up": "+Z",
        "blender_version": bpy.app.version_string,
        "source_blend": "chair.blend",
        "parts": written,
        "total_triangles": sum(part["triangles"] for part in written.values()),
        "assembly_contacts": contacts,
        "topology_checks": ["closed manifold", "consistent outward winding", "nonzero face area", "PLY round trip"],
        "review_audit": audit,
    }
    setup_preview(scene)
    bpy.context.preferences.filepaths.save_version = 0
    bpy.ops.wm.save_as_mainfile(filepath=str(output / "chair.blend"), compress=True)
    (output / "asset_manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print("RESULT", json.dumps({"triangles": manifest["total_triangles"], "parts": len(written)}), flush=True)
    if not args.no_render:
        scene.render.filepath = str(output / "chair_preview.png")
        bpy.ops.render.render(write_still=True)


if __name__ == "__main__":
    main()
