"""Which device Blender renders battle maps on here: GPU (a card render.py's gpu() can use) or CPU.

    blender -b --factory-startup -P device.py -- <code folder>

Prints ``DEVICE GPU <kind>`` or ``DEVICE CPU NONE``. Only render.py's ``gpu()`` is run (its other top-level code
needs a scene), so the answer is the one a render would get. The worker runs it once at start-up (#159).
"""
import ast
import sys
from pathlib import Path

import bpy

src = (Path(sys.argv[sys.argv.index("--") + 1]) / "render.py").read_text(encoding="utf-8")
keep = [n for n in ast.parse(src).body if (isinstance(n, ast.FunctionDef) and n.name == "gpu")
        or (isinstance(n, ast.Assign) and any(getattr(t, "id", "") == "DEVICE" for t in n.targets))]
ns = {"bpy": bpy}
exec(compile(ast.Module(keep, []), "render.py", "exec"), ns)
print("DEVICE", ns["gpu"](), ns["DEVICE"]["kind"], flush=True)
