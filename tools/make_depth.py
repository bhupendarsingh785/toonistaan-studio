#!/usr/bin/env python3
"""Reference photo -> depth map (Depth-Anything-V2). Actions par chalta hai (16GB)."""
import sys
from pathlib import Path
import numpy as np
from PIL import Image
import torch
from transformers import AutoImageProcessor, AutoModelForDepthEstimation


def main():
    mid = "depth-anything/Depth-Anything-V2-Small-hf"
    proc = AutoImageProcessor.from_pretrained(mid)
    model = AutoModelForDepthEstimation.from_pretrained(mid).eval()

    src = Path(sys.argv[1]); outd = Path(sys.argv[2]); outd.mkdir(parents=True, exist_ok=True)
    for p in sorted(src.glob("*.jpg")):
        img = Image.open(p).convert("RGB")
        with torch.no_grad():
            out = model(**proc(images=img, return_tensors="pt")).predicted_depth
        d = torch.nn.functional.interpolate(out.unsqueeze(1), size=img.size[::-1],
                                            mode="bicubic", align_corners=False)[0, 0]
        dn = (d - d.min()) / (d.max() - d.min() + 1e-9)
        Image.fromarray((dn.numpy() * 255).astype("uint8")).save(outd / (p.stem + "_depth.png"))
        print("depth:", p.name, flush=True)



if __name__ == "__main__":
    main()
