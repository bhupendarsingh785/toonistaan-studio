#!/usr/bin/env python3
"""2D silhouette animation render (canvas + Playwright)."""
import asyncio, os, subprocess
from pathlib import Path
from playwright.async_api import async_playwright
FPS=int(os.environ.get("FPS","24")); DUR=float(os.environ.get("DUR","12"))
SCENE=os.environ.get("SCENE","village"); OUT=Path(os.environ.get("OUT","anim.mp4"))
HTML=Path(__file__).parent/"scene"/"anim2d.html"
async def main():
    d=Path("/tmp/a2"); d.mkdir(exist_ok=True)
    async with async_playwright() as p:
        b=await p.chromium.launch(args=["--no-sandbox","--disable-dev-shm-usage"])
        pg=await b.new_page(viewport={"width":1280,"height":720}, device_scale_factor=2)
        await pg.goto(f"file://{HTML.resolve()}?s={SCENE}")
        await pg.wait_for_function("window.READY===true", timeout=30000)
        n=int(FPS*DUR)
        for i in range(n):
            await pg.evaluate(f"window.setTime({i/FPS})")
            await pg.screenshot(path=str(d/f"f{i:05d}.png"))
        await b.close()
    subprocess.run(["ffmpeg","-v","quiet","-y","-framerate",str(FPS),"-i",str(d/"f%05d.png"),
                    "-vf","scale=1280:720:flags=lanczos","-c:v","libx264","-preset","slow","-crf","17","-pix_fmt","yuv420p","-tune","animation",str(OUT)],check=True)
    print("done:",OUT,flush=True)
asyncio.run(main())
