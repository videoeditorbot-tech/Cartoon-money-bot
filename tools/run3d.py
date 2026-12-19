"""python tools/run3d.py [assets_dir] [أسماء...]  -> assets/backgrounds/bg3d_*.png"""
import sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from rt3d import Scene, render
import bg3d_scenes
REG = dict(bg3d_scenes.REG)
try:
    import bg3d_scenes2
    REG.update(bg3d_scenes2.REG)
except ImportError:
    pass

def main():
    a = sys.argv[1:]
    out = Path(a[0] if a else "assets") / "backgrounds"
    out.mkdir(parents=True, exist_ok=True)
    ss = 1.5
    names = [x for x in a[1:] if not x.startswith("--")] or list(REG)
    for x in a[1:]:
        if x.startswith("--ss="):
            ss = float(x[5:])
    for n in names:
        t = time.time()
        sc = Scene()
        REG[n](sc)
        render(sc, out / f"{n}.png", ss=ss)
        print("ok", n, round(time.time() - t), "s", flush=True)

if __name__ == "__main__":
    main()
