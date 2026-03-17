"""
Text2CAD Assembly Pipeline
---------------------------
Layer 0: Router classifies query as parametric or non-parametric
Layer 1: LLM decomposes user query → components + spatial relationship JSON
Layer 2: Text2CAD API generates a .step file per component
Layer 3: CadQuery assembles all components into a single .step

Usage:
    python pipeline.py --query "A desk lamp with a circular base, vertical pole, and conical shade"
    python pipeline.py --query "..." --output my_model.step --debug

Requirements:
    pip install cadquery requests python-dotenv
"""

import argparse
import math
import json
import os
import sys
import time
import requests
import cadquery as cq
from pathlib import Path
from dotenv import load_dotenv
load_dotenv()

from router import classify_query


# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------

OPENSCAD = False  # If True, skip Text2CAD pipeline and generate OpenSCAD code via LLM instead

TEXT2CAD_API     = "http://localhost:5002/text2cad"
OPENROUTER_KEY   = os.environ.get("OPENROUTER_API_KEY", "")
OPENROUTER_MODEL = "google/gemini-3.1-flash-lite-preview"   # swap to any OpenRouter model slug

OUTPUT_DIR     = Path("outputs")
COMPONENTS_DIR = OUTPUT_DIR / "components"
ASSEMBLIES_DIR = OUTPUT_DIR / "assemblies"
PROMPT_PATH    = Path(__file__).parent / "prompts" / "decomposer_system.txt"

IMPROVEMENT_PROMPT = """Rewrite the user's request so that it becomes a clearer, more detailed 3D modeling description suitable for generating OpenSCAD code. Keep the meaning of the original request intact, but describe the object in terms of the main components that naturally make it up and how those parts relate to one another in space.

Identify the core structural elements that would normally exist for this kind of object (for example, bases, walls, handles, rims, lids, supports, connectors, or reinforcement only when they logically belong). For each key element, briefly suggest a simple geometric shape that could represent it (e.g., "cylindrical wall," "ring-shaped handle," "flat circular base," "slightly rounded rim"). These shape suggestions are descriptive hints, not strict rules.

Preserve any dimensions explicitly mentioned by the user, without adding or changing measurements. When dimensions are not provided, describe the form and relationships only, without inventing numeric values. Emphasize orientation and attachment points (what sits at the bottom, what extends upward, what attaches to the side, what surrounds an opening), and explain how parts intersect or join in 3D space in straightforward, practical terms.

Do not produce code. Do not reference modeling tools. Produce only a short natural-language description that is clear, organized, and directly useful for a system that will later convert the text into a 3D model.

If the original request already includes structure or detail, refine and clarify it while preserving its intent. When the request is very simple, expand it only enough to express the object as a coherent set of basic parts and shapes, without adding features that are not clearly implied.
"""

OPENSCAD_PROMPT = """
Generate OpenSCAD code that precisely models the object described in the user's text. Prioritize accuracy: every feature, proportion, and relationship between parts must match the description as literally as possible. Respect orientation explicitly — correctly position and align all constituent objects in 3D space so that the final model makes intuitive physical sense when viewed from standard axes (X left–right, Y front–back, Z up–down). The resulting code must compile without errors or warnings, and the output should be immediately 3D-printable: it must be watertight, manifold, non-self-intersecting, and free of accidental internal geometry. Use the exact dimensions given by the user; do not adjust, scale, reinterpret, or substitute alternatives. If the description includes no dimensions, automatically constrain the model to fit entirely within a 10 cm × 10 cm × 10 cm bounding box while preserving logical proportions. Prefer parametric variables, clear structure, and reusable modules. Place the model near the origin, avoid unnecessary booleans, and ensure flat bases rest on Z=0 when reasonable. Add concise comments that explain the intent of key sections. Where the description is ambiguous, choose the simplest plausible interpretation and maintain internal consistency rather than inventing extra details. The final model should be suitable for export to STL and 3D printing.

Output rules (strict):
Always return only valid OpenSCAD code. Do not include explanations, summaries, markdown, backticks, conversational text, or any formatting outside the code. No prefaces, no post-text, no alternative suggestions — just the final OpenSCAD file contents.

OUTPUT ONLY THE OpenSCAD CODE AS A TEXT WITHOUT ANY BACKTICKS, AVOID ANY OTHER CONTENT THAT DOES NOT BELONG TO THE OPENSCAD CODE.
"""


# ---------------------------------------------------------------------------
# Layer 0: Non-parametric path (stub — to be implemented)
# ---------------------------------------------------------------------------

def generate_non_parametric(user_query: str, debug: bool = False):
    """
    Placeholder for the non-parametric CAD generation path.
    Will handle organic / freeform geometry that cannot be built from primitives.
    """
    pass


# ---------------------------------------------------------------------------
# OpenSCAD generation path (LLM-based, crude but effective)
# ---------------------------------------------------------------------------

def generate_openscad(user_query: str, debug: bool = False):
    """Call OpenRouter twice (improve prompt → generate OpenSCAD) and dump the .scad file."""

    if not OPENROUTER_KEY:
        print("[OpenSCAD] ERROR: OPENROUTER_API_KEY env var not set.")
        sys.exit(1)

    def llm(system_prompt, user_content):
        resp = requests.post(
            "https://openrouter.ai/api/v1/chat/completions",
            headers={
                "Authorization": f"Bearer {OPENROUTER_KEY}",
                "Content-Type": "application/json",
            },
            json={
                "model": OPENROUTER_MODEL,
                "max_tokens": 4000,
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user",   "content": user_content},
                ],
            },
            timeout=60,
        )
        resp.raise_for_status()
        return resp.json()["choices"][0]["message"]["content"].strip()

    print("[OpenSCAD] Improving prompt...")
    improved = llm(IMPROVEMENT_PROMPT, user_query)
    if debug:
        print(f"[OpenSCAD] Improved prompt:\n{improved}\n")

    print("[OpenSCAD] Generating OpenSCAD code...")
    scad_code = llm(OPENSCAD_PROMPT, improved)
    if debug:
        print(f"[OpenSCAD] Raw output:\n{scad_code}\n")

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    timestamp = int(time.time())
    out_path  = OUTPUT_DIR / f"model_{timestamp}.scad"
    out_path.write_text(scad_code)
    print(f"[OpenSCAD] Done → {out_path}")


# ---------------------------------------------------------------------------
# Layer 1: Decomposer
# ---------------------------------------------------------------------------

def decompose_query(user_query: str, debug: bool = False) -> dict:
    """Call an LLM via OpenRouter to decompose the query into components + spatial relationships."""

    if not OPENROUTER_KEY:
        print("[Decomposer] ERROR: OPENROUTER_API_KEY env var not set.")
        sys.exit(1)

    system_prompt = PROMPT_PATH.read_text()

    print(f"\n[Decomposer] Sending query to OpenRouter ({OPENROUTER_MODEL})...")
    try:
        resp = requests.post(
            "https://openrouter.ai/api/v1/chat/completions",
            headers={
                "Authorization": f"Bearer {OPENROUTER_KEY}",
                "Content-Type": "application/json",
            },
            json={
                "model": OPENROUTER_MODEL,
                "max_tokens": 2000,
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user",   "content": user_query},
                ],
            },
            timeout=60,
        )
        resp.raise_for_status()
    except requests.exceptions.RequestException as e:
        print(f"[Decomposer] ERROR calling OpenRouter: {e}")
        sys.exit(1)

    raw = resp.json()["choices"][0]["message"]["content"].strip()

    if debug:
        print(f"\n[Decomposer] Raw LLM output:\n{raw}\n")

    # Strip markdown fences if the model wrapped JSON in ```json ... ```
    if raw.startswith("```"):
        raw = raw.split("```")[1]
        if raw.startswith("json"):
            raw = raw[4:]
        raw = raw.strip()

    try:
        plan = json.loads(raw)
    except json.JSONDecodeError as e:
        print(f"[Decomposer] ERROR: LLM output was not valid JSON: {e}")
        print(f"Raw output was:\n{raw}")
        sys.exit(1)

    print(f"[Decomposer] Found {len(plan['components'])} components:")
    for c in plan["components"]:
        print(f"  - {c['id']}: {c['label']}")

    print(f"[Decomposer] Found {len(plan['relationships'])} relationships:")
    for r in plan["relationships"]:
        print(f"  - {r['child']} → {r['parent']} via {r['constraint']} on {r['parent_face']} face [{r['boolean_op']}]")

    return plan


# ---------------------------------------------------------------------------
# Layer 2: Text2CAD runner
# ---------------------------------------------------------------------------

def run_text2cad(component: dict, debug: bool = False) -> Path:
    """Call Text2CAD API for a single component, return path to .step file."""

    comp_id = component["id"]
    prompt  = component["text2cad_prompt"]

    print(f"\n[Text2CAD] Generating {comp_id} ({component['label']})...")
    if debug:
        print(f"  Prompt: {prompt}")

    try:
        resp = requests.post(
            TEXT2CAD_API,
            json={"prompt": prompt},
            timeout=120,
        )
        resp.raise_for_status()
    except requests.exceptions.RequestException as e:
        print(f"[Text2CAD] ERROR calling API for {comp_id}: {e}")
        sys.exit(1)

    data = resp.json()
    step_path = data.get("step_file") or data.get("step_file_path") or data.get("file_path") or data.get("path")

    if not step_path:
        print(f"[Text2CAD] ERROR: No file path in response: {data}")
        sys.exit(1)

    step_path = Path(step_path)
    if not step_path.exists():
        print(f"[Text2CAD] ERROR: Returned path does not exist: {step_path}")
        sys.exit(1)

    print(f"[Text2CAD] {comp_id} → {step_path}")
    return step_path


def run_all_text2cad(plan: dict, debug: bool = False) -> dict:
    """Run Text2CAD for all components. Returns {component_id: step_path}."""
    step_files = {}
    for component in plan["components"]:
        step_files[component["id"]] = run_text2cad(component, debug=debug)
    return step_files


# ---------------------------------------------------------------------------
# Layer 3: CadQuery Assembler
# ---------------------------------------------------------------------------

def get_bounding_box(shape: cq.Shape):
    """Return (xmin, ymin, zmin, xmax, ymax, zmax)."""
    bb = shape.BoundingBox()
    return bb.xmin, bb.ymin, bb.zmin, bb.xmax, bb.ymax, bb.zmax


def auto_orient(shape: cq.Shape, target_size: list) -> cq.Shape:
    """
    Rotate shape so its dominant bbox axis aligns with the target_size dominant axis.
    Text2CAD outputs in arbitrary orientations — a pole intended along Z may come out along X or Y.
    """
    xmin, ymin, zmin, xmax, ymax, zmax = get_bounding_box(shape)
    dx = xmax - xmin or 1e-6
    dy = ymax - ymin or 1e-6
    dz = zmax - zmin or 1e-6

    shape_dims   = {"x": dx, "y": dy, "z": dz}
    shape_major  = max(shape_dims, key=shape_dims.get)
    target_dims  = {"x": target_size[0], "y": target_size[1], "z": target_size[2]}
    target_major = max(target_dims, key=target_dims.get)

    if shape_major == target_major:
        return shape

    rotations = {
        ("x", "z"): ((0, 1, 0),  90),
        ("z", "x"): ((0, 1, 0), -90),
        ("y", "z"): ((1, 0, 0), -90),
        ("z", "y"): ((1, 0, 0),  90),
        ("x", "y"): ((0, 0, 1), -90),
        ("y", "x"): ((0, 0, 1),  90),
    }
    rotation = rotations.get((shape_major, target_major))
    if rotation:
        axis, angle = rotation
        shape = shape.rotate((0, 0, 0), axis, angle)
    return shape


def normalize_shape(shape: cq.Shape, target_size: list) -> cq.Shape:
    """
    1. Center at origin
    2. Auto-orient so dominant axis matches target_size dominant axis
    3. Scale to fit target_size (proportions preserved)
    """
    xmin, ymin, zmin, xmax, ymax, zmax = get_bounding_box(shape)
    cx, cy, cz = (xmin + xmax) / 2, (ymin + ymax) / 2, (zmin + zmax) / 2
    shape = shape.translate((-cx, -cy, -cz))

    shape = auto_orient(shape, target_size)

    xmin, ymin, zmin, xmax, ymax, zmax = get_bounding_box(shape)
    dx = xmax - xmin or 1
    dy = ymax - ymin or 1
    dz = zmax - zmin or 1
    sx = target_size[0] / dx
    sy = target_size[1] / dy
    sz = target_size[2] / dz
    scale = min(sx, sy, sz)

    shape = shape.scale(scale)
    return shape


def face_normal_safe(face) -> tuple:
    try:
        pt = face.Center()
        n  = face.normalAt(pt)
        return n.x, n.y, n.z
    except Exception:
        pass

    try:
        verts = list(face.Vertices())
        if len(verts) >= 2:
            mid_x = (verts[0].X + verts[1].X) / 2
            mid_y = (verts[0].Y + verts[1].Y) / 2
            mid_z = (verts[0].Z + verts[1].Z) / 2
            from OCP.gp import gp_Pnt
            from OCP.BRep import BRep_Tool
            from OCP.GeomAPI import GeomAPI_ProjectPointOnSurf
            surf = BRep_Tool.Surface_s(face.wrapped)
            proj = GeomAPI_ProjectPointOnSurf(gp_Pnt(mid_x, mid_y, mid_z), surf)
            if proj.NbPoints() > 0:
                u, v = proj.LowerDistanceParameters()
                from OCP.gp import gp_Vec
                p, du, dv = surf.D1(u, v)
                normal = du.Crossed(dv)
                normal.Normalize()
                return normal.X(), normal.Y(), normal.Z()
    except Exception:
        pass

    bb = face.BoundingBox()
    cx = (bb.xmin + bb.xmax) / 2
    cy = (bb.ymin + bb.ymax) / 2
    cz = (bb.zmin + bb.zmax) / 2
    length = (cx**2 + cy**2 + cz**2) ** 0.5 or 1
    return cx / length, cy / length, cz / length


def get_face_center(shape: cq.Shape, face_name: str):
    face_normals = {
        "top":    ( 0,  0,  1),
        "bottom": ( 0,  0, -1),
        "front":  ( 0, -1,  0),
        "back":   ( 0,  1,  0),
        "left":   (-1,  0,  0),
        "right":  ( 1,  0,  0),
    }
    target = face_normals.get(face_name)
    if not target:
        raise ValueError(f"Unknown face '{face_name}'. Use: {list(face_normals)}")

    tx, ty, tz = target
    best_face, best_dot = None, -2.0

    for face in shape.Faces():
        nx, ny, nz = face_normal_safe(face)
        dot = nx * tx + ny * ty + nz * tz
        if dot > best_dot:
            best_dot = dot
            best_face = face

    bb = best_face.BoundingBox()
    cx = (bb.xmin + bb.xmax) / 2
    cy = (bb.ymin + bb.ymax) / 2
    cz = (bb.zmin + bb.zmax) / 2
    return cx, cy, cz


def apply_constraint(child, parent, constraint, parent_face, offset):
    _, _, czmin, _, _, czmax = get_bounding_box(child)
    child_half_z = (czmax - czmin) / 2

    fx, fy, fz = get_face_center(parent, parent_face)
    ox, oy, oz = offset

    if constraint in ("centered_on_face", "coaxial_on_face"):
        return child.translate((fx + ox, fy + oy, fz + child_half_z + oz))
    elif constraint == "flush_face":
        return child.translate((fx + ox, fy + oy, fz + oz))
    elif constraint == "offset_from_face":
        return child.translate((fx + ox, fy + oy, fz - oz))
    else:
        print(f"[Assembler] WARNING: Unknown constraint '{constraint}', using centered_on_face")
        return child.translate((fx + ox, fy + oy, fz + child_half_z + oz))


def assemble(plan: dict, step_files: dict, debug: bool = False) -> cq.Shape:
    print("\n[Assembler] Starting assembly...")
    comp_map  = {c["id"]: c for c in plan["components"]}
    shape_map = {}

    print("[Assembler] Loading and normalizing components...")
    for comp_id in plan["assembly_order"]:
        comp  = comp_map[comp_id]
        raw   = cq.importers.importStep(str(step_files[comp_id]))
        shape = raw.val()
        shape = normalize_shape(shape, comp["approx_size"])
        shape_map[comp_id] = shape

        if debug:
            bb = get_bounding_box(shape)
            print(f"  {comp_id} ({comp['label']}) bbox: {[round(v, 3) for v in bb]}")

    root_id   = plan["assembly_order"][0]
    assembled = shape_map[root_id]
    processed = {root_id}
    print(f"[Assembler] Root: {root_id} ({comp_map[root_id]['label']})")

    for rel in plan["relationships"]:
        child_id  = rel["child"]
        parent_id = rel["parent"]

        if parent_id not in processed:
            print(f"[Assembler] WARNING: parent {parent_id} not yet placed — skipping {child_id}")
            continue

        radial  = rel.get("radial_pattern")
        bool_op = rel.get("boolean_op", "union")

        if radial and radial.get("count", 1) > 1:
            count  = radial["count"]
            radius = radial.get("radius", 0.0)
            axis   = radial.get("axis", "z").lower()

            base_positioned = apply_constraint(
                child       = shape_map[child_id],
                parent      = shape_map[parent_id],
                constraint  = rel["constraint"],
                parent_face = rel["parent_face"],
                offset      = rel["offset"],
            )

            fx, fy, fz      = get_face_center(shape_map[parent_id], rel["parent_face"])
            rotation_origin = (fx, fy, fz)

            print(f"[Assembler] {child_id} → {parent_id} | radial x{count} r={radius} axis={axis} | {bool_op}")

            for i in range(count):
                angle_deg = 360.0 * i / count
                angle_rad = math.radians(angle_deg)

                if radius > 0:
                    if axis == "z":
                        dx, dy, dz = math.cos(angle_rad) * radius, math.sin(angle_rad) * radius, 0
                    elif axis == "y":
                        dx, dy, dz = math.cos(angle_rad) * radius, 0, math.sin(angle_rad) * radius
                    else:
                        dx, dy, dz = 0, math.cos(angle_rad) * radius, math.sin(angle_rad) * radius
                    instance = base_positioned.translate((dx, dy, dz))
                else:
                    instance = base_positioned

                if axis == "z":
                    rot_axis = (0, 0, 1)
                elif axis == "y":
                    rot_axis = (0, 1, 0)
                else:
                    rot_axis = (1, 0, 0)

                instance = instance.rotate(rotation_origin, rot_axis, angle_deg)

                if bool_op == "cut":
                    assembled = assembled.cut(instance)
                else:
                    assembled = assembled.fuse(instance)

            shape_map[child_id] = base_positioned

        else:
            print(f"[Assembler] {child_id} → {parent_id} | {rel['constraint']} | {rel['parent_face']} | {bool_op}")

            positioned = apply_constraint(
                child       = shape_map[child_id],
                parent      = shape_map[parent_id],
                constraint  = rel["constraint"],
                parent_face = rel["parent_face"],
                offset      = rel["offset"],
            )

            if bool_op == "cut":
                assembled = assembled.cut(positioned)
            else:
                assembled = assembled.fuse(positioned)

            shape_map[child_id] = positioned

        processed.add(child_id)

    print("[Assembler] Assembly complete.")
    return assembled


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(description="Text2CAD Assembly Pipeline")
    parser.add_argument("--query",     required=True, help="Natural language description of the object")
    parser.add_argument("--output",    default=None,  help="Output .step filename (default: auto-named)")
    parser.add_argument("--debug",     action="store_true")
    parser.add_argument("--plan-only", action="store_true", help="Only run decomposer, skip Text2CAD")
    args = parser.parse_args()

    COMPONENTS_DIR.mkdir(parents=True, exist_ok=True)
    ASSEMBLIES_DIR.mkdir(parents=True, exist_ok=True)

    # -------------------------------------------------------------------------
    # DIRTY FLAG SWITCH — flip OPENSCAD at the top of the file to toggle paths
    # -------------------------------------------------------------------------
    if OPENSCAD:
        generate_openscad(args.query, debug=args.debug)
        return

    # Layer 0: Route
    model_type = classify_query(args.query, debug=args.debug)

    if model_type == "non_parametric":
        generate_non_parametric(args.query, debug=args.debug)
        return

    # Layer 1
    plan = decompose_query(args.query, debug=args.debug)

    if args.plan_only:
        print("\n[Plan JSON]")
        print(json.dumps(plan, indent=2))
        return

    if args.debug:
        print("\n[Plan JSON]")
        print(json.dumps(plan, indent=2))

    # Layer 2
    step_files = run_all_text2cad(plan, debug=args.debug)

    # Layer 3
    final_shape = assemble(plan, step_files, debug=args.debug)

    # Export
    timestamp = int(time.time())
    out_name  = args.output or f"assembly_{timestamp}.step"
    out_path  = ASSEMBLIES_DIR / out_name
    cq.exporters.export(final_shape, str(out_path))
    print(f"\n[Pipeline] Done → {out_path}")


if __name__ == "__main__":
    main()