"""Build the Kitchen triangle-query compute kernel via Slang's GLSL frontend."""
import argparse
from pathlib import Path
import subprocess

SOURCE = Path("shaders/nri_hybrid_direct_shadow.comp")
FLAGS = ["-DRT_TRANSPORT_POLICY=1", "-DRT_TRIANGLE_QUERY=1", "-DRT_MIS_BALANCE_256=256",
         "-DRT_MARS109=4", "-DRT_NO_WITNESS99", "-DRT_ENDPOINT99",
         "-DRT_AREA_TEST_SEED=42", "-DRT_WALK_TEST_SEED=42"]


def material_flags(scene):
    kinds = set()
    for line in scene.read_text().splitlines():
        words = line.split("#")[0].split()
        if not words:
            continue
        if words[0] == "material" and len(words) >= 3:
            kinds.add(words[2])
        elif words[0] not in {"camera", "size", "albedo-map", "obj", "quad"}:
            return []
    if not kinds or kinds - {"diffuse", "mirror", "glass", "ggx", "light", "openpbr_metal"}:
        return []
    flags = ["-DRT_FLAT_MATERIALS=1"]
    if "openpbr_metal" in kinds:
        flags.append("-DRT_HAS_METAL=1")
        if "ggx" not in kinds:
            flags.append("-DRT_ALL_GGX_METAL=1")
    return flags


def build(output, scene=None, slangc="slangc"):
    flags = material_flags(scene) if scene else []
    source = subprocess.check_output(["glslangValidator", "-E", "-S", "comp", *FLAGS, *flags, SOURCE])
    # Slang's GLSL compatibility library lacks the SkipAABBsKHR flag name.
    glsl = output.with_suffix(".glsl")
    glsl.write_bytes(source.replace(b"gl_RayFlagsSkipAABBEXT", b"512u"))
    subprocess.run([slangc, glsl, "-allow-glsl", "-entry", "main", "-stage", "compute",
                    "-target", "spirv", "-profile", "spirv_1_5", "-O3", "-o", output], check=True)
    subprocess.run(["spirv-val", "--target-env", "vulkan1.2", output], check=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--scene", type=Path)
    parser.add_argument("--slangc", default="slangc")
    build(**vars(parser.parse_args()))
