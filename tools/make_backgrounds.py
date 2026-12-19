"""
يولّد خلفيات جديدة 1600x900 (أماكن شغل المهن + أماكن خارجية + مصر) بنفس الستايل المسطّح.
الاستخدام:  python tools/make_backgrounds.py [assets_dir] [اسم_خلفية ...]
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from bglib import BG  # noqa: E402
import bg_places_a  # noqa: E402
try:
    import bg_places_b  # noqa: E402
    REG = {**bg_places_a.REG, **bg_places_b.REG}
except ImportError:
    REG = dict(bg_places_a.REG)


def main():
    args = sys.argv[1:]
    out = Path(args[0] if args else "assets") / "backgrounds"
    out.mkdir(parents=True, exist_ok=True)
    names = args[1:] or list(REG)
    for n in names:
        c = BG()
        try:
            REG[n](c)
            c.save(out / f"{n}.png")
            print("ok", n, flush=True)
        except Exception as e:  # noqa: BLE001
            print("FAIL", n, repr(e), flush=True)


if __name__ == "__main__":
    main()
