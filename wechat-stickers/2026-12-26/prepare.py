"""Verify and unpack the seven submission packages without overwriting edits."""
from pathlib import Path, PurePosixPath
import hashlib
import json
import zipfile

root = Path(__file__).resolve().parent
manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
out = root / "prepared"
for item in manifest:
    path = root / item["file"]
    data = path.read_bytes()
    if len(data) != item["bytes"] or hashlib.sha256(data).hexdigest() != item["sha256"]:
        raise ValueError(f"Checksum mismatch: {path}")
    with zipfile.ZipFile(path) as z:
        if z.testzip():
            raise ValueError(f"Invalid archive: {path}")
        files = [i for i in z.infolist() if not i.is_dir()]
        if sum("/微信表情/" in i.filename and i.filename.endswith(".png") for i in files) != item["stickers"]:
            raise ValueError(f"Sticker count mismatch: {path}")
        if sum("/投稿配套/" in i.filename for i in files) != item["support_assets"]:
            raise ValueError(f"Support count mismatch: {path}")
        for i in files:
            p = PurePosixPath(i.filename)
            if p.is_absolute() or ".." in p.parts or "\\" in i.filename:
                raise ValueError(f"Unsafe archive path: {i.filename}")
            target = out.joinpath(*p.parts)
            content = z.read(i)
            if target.exists():
                if target.read_bytes() != content:
                    print(f"Preserved local edit: {target}")
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)
    print(f"OK {item['name']}: {item['stickers']} stickers, {item['support_assets']} supporting assets")
print(f"Ready: {out}")
