#!/usr/bin/env python3
"""Depth-parallax shot render (asli 3D camera move, slideshow nahi)."""
import asyncio, os, subprocess, sys
from pathlib import Path


def main():
    try:
        from playwright.async_api import async_playwright
    except ImportError as e:
        print(f"{n}: playwright nahi — {e}"); return
    FPS=int(os.environ.get("FPS","24")); DUR=float(os.environ.get("DUR","12"))
    HTML=Path(__file__).parent/"scene"/"parallax.html"
    async def main():
        img=os.environ["PIMG"]; dep=os.environ["PDEP"]; move=os.environ.get("MOVE","dolly_in")
        out=Path(os.environ.get("POUT","shot.mp4"))
        d=Path("/tmp/pf"); d.mkdir(exist_ok=True)
        async with async_playwright() as p:
            b=await p.chromium.launch(args=["--use-gl=swiftshader","--enable-unsafe-swiftshader","--no-sandbox","--disable-dev-shm-usage"])
            pg=await b.new_page(viewport={"width":1280,"height":720})
            await pg.goto(f"file://{HTML.resolve()}?img={img}&depth={dep}&move={move}")
            await pg.wait_for_function("window.READY === true", timeout=60000)
            n=int(FPS*DUR)
            for i in range(n):
                await pg.evaluate(f"window.setTime({i/FPS})")
                await pg.screenshot(path=str(d/f"f{i:05d}.png"))
            await b.close()
        subprocess.run(["ffmpeg","-v","quiet","-y","-framerate",str(FPS),"-i",str(d/"f%05d.png"),
                        "-c:v","libx264","-preset","veryfast","-crf","19","-pix_fmt","yuv420p",str(out)],check=True)
        print("done:",out,flush=True)
    asyncio.run(main())



if __name__ == "__main__":
    main()
