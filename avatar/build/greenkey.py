# greenkey.py <picture.png> [--protect x0,y0,x1,y1 ...]
# Makes the flat green background of a generated picture transparent (the image generator paints green when it cannot
# write transparency). Alpha comes from the green spill and the colour is un-mixed, but a pixel only becomes
# (semi)transparent when it lies within NEAR px of a mostly-background pixel, so greenish highlights inside the figure
# (a rainbow sheen, a green gem) keep their colour. Keeps the original as _tries/<name>_greenbg.png beside the picture.
import sys, os, shutil
import numpy as np
from PIL import Image, ImageFilter
NEAR = 4
p = sys.argv[1]
# optional: --protect x0,y0,x1,y1 (repeatable): inside these boxes nothing becomes transparent (use for a sheen that is green enough
# to pass as background, e.g. the highlight on the bangs)
boxes = [[int(v) for v in sys.argv[i + 1].split(",")] for i, v in enumerate(sys.argv) if v == "--protect"]
im = Image.open(p).convert("RGBA")
a = np.asarray(im).astype(np.float32)
if (a[..., 3] < 250).mean() > 0.02:
    print("already has transparency, nothing done"); sys.exit(0)
c = np.concatenate([a[:12, :12, :3].reshape(-1, 3), a[:12, -12:, :3].reshape(-1, 3), a[-12:, :12, :3].reshape(-1, 3), a[-12:, -12:, :3].reshape(-1, 3)])
bg = np.median(c, 0)
print("background colour", bg)
if not (bg[1] > 180 and bg[0] < 110 and bg[2] < 110):
    print("background is not green, nothing done"); sys.exit(1)
rgb = a[..., :3]
spill = rgb[..., 1] - np.maximum(rgb[..., 0], rgb[..., 2])
full = bg[1] - max(bg[0], bg[2])
t = np.clip(spill / full, 0, 1)
al = 1 - t
al = np.where(al < 0.06, 0, np.where(al > 0.94, 1, al))
pure = Image.fromarray(((al < 0.5) * 255).astype(np.uint8), "L").filter(ImageFilter.MaxFilter(2 * NEAR + 1))
near = np.asarray(pure) > 0
for x0, y0, x1, y1 in boxes:
    near[y0:y1, x0:x1] = False
prot = (~near) & (al < 1)
al = np.where(near, al, 1.0)
ka = al[..., None]
out = np.where(ka > 0.02, (rgb - bg * (1 - ka)) / np.maximum(ka, 0.02), 0)
out = np.where(prot[..., None], rgb, out)
res = np.dstack([np.clip(out, 0, 255), al * 255]).astype(np.uint8)
tries = os.path.join(os.path.dirname(p), "_tries"); os.makedirs(tries, exist_ok=True)
shutil.copy(p, os.path.join(tries, os.path.basename(p)[:-4] + "_greenbg.png"))
Image.fromarray(res, "RGBA").save(p)
try:
    from scipy import ndimage
    lab, n = ndimage.label(al < 0.97)
    edge = set(np.unique(np.concatenate([lab[0], lab[-1], lab[:, 0], lab[:, -1]])))
    for i, sl in enumerate(ndimage.find_objects(lab), 1):
        if i not in edge:
            k = int((lab[sl] == i).sum())
            if k >= 8: print("enclosed transparent island: %d px at x %d..%d y %d..%d" % (k, sl[1].start, sl[1].stop, sl[0].start, sl[0].stop))
except ImportError:
    print("(scipy missing: no island report)")
print("keyed: opaque %.1f%%  half %.2f%%  protected inside px %d" % (100 * (al > 0.5).mean(), 100 * ((al > 0.03) & (al < 0.97)).mean(), int(prot.sum())))
