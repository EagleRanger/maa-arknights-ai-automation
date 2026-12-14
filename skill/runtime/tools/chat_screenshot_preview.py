"""Make a small local reference image for a chat; keep evidence images untouched."""
import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import tempfile

from PIL import Image


def prepare(screenshot,crop=None):
    source = Path(screenshot).resolve(strict=True)
    with Image.open(source) as im:
        original_size=im.size
        if crop:
            l, t, r, b = crop
            if not (0 <= l < r <= im.width and 0 <= t < b <= im.height):
                raise ValueError("crop must be inside the original image")
        view = (im.crop(tuple(crop)) if crop else im).convert("RGB")
    for edge in (1440, 1200, 960, 720):
        view.thumbnail((edge, edge), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        view.save(buf, "JPEG", quality=82, optimize=True)
        if buf.tell() <= 256 * 1024:
            break
    else:
        raise ValueError("preview exceeds 256 KiB; specify a smaller --crop")
    data = buf.getvalue()
    cache = Path(tempfile.gettempdir()) / "arknights-chat-previews"
    cache.mkdir(exist_ok=True)
    target = cache / (hashlib.sha256(data).hexdigest() + ".jpg")
    # The screenshot is only ever opened for reading. Publish identical
    # previews atomically; unrelated evidence and capture directories stay clean.
    if not target.exists() or target.read_bytes() != data:
        out = tempfile.NamedTemporaryFile(dir=cache, suffix=".tmp", delete=False)
        tmp = Path(out.name)
        try:
            with out:
                out.write(data)
            os.replace(tmp, target)
        finally:
            tmp.unlink(missing_ok=True)
    return {"preview": str(target), "size": view.size, "bytes": len(data),
        "original_size":original_size,"source_box":crop or [0,0,*original_size]}

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("screenshot", type=Path)
    parser.add_argument("--crop", nargs=4, type=int, metavar=("LEFT", "TOP", "RIGHT", "BOTTOM"))
    args = parser.parse_args()
    print(json.dumps(prepare(args.screenshot,args.crop),ensure_ascii=False))


if __name__ == "__main__":
    main()
