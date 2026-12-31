#!/usr/bin/env python3
"""three.js scene ko frame-by-frame render karke MP4 banao (Playwright)."""
import asyncio, os, sys, subprocess
from pathlib import Path


def main():
    try:
        from playwright.async_api import async_playwright
    except ImportError as e:
        print(f"{n}: playwright nahi — {e}"); return
    FPS = int(os.environ.get("SCENE_FPS", "24"))
    DUR = float(os.environ.get("SCENE_DUR", "12"))
    W, H = 1280, 720
    OUT = Path(os.environ.get("SCENE_OUT", "scene.mp4"))
    HTML = Path(__file__).parent / "scene" / "katha.html"

    async def main():
        frames = Path("/tmp/frames"); frames.mkdir(exist_ok=True)
        async with async_playwright() as p:
            b = await p.chromium.launch(args=["--use-gl=swiftshader", "--enable-unsafe-swiftshader",
                                              "--disable-dev-shm-usage", "--no-sandbox"])
            pg = await b.new_page(viewport={"width": W, "height": H})
            await pg.goto(f"file://{HTML.resolve()}")
            await pg.wait_for_function("window.READY === true", timeout=60000)
            n = int(FPS * DUR)
            for i in range(n):
                t = i / FPS
                await pg.evaluate(f"window.setTime({t})")
                await pg.screenshot(path=str(frames / f"f{i:05d}.png"))
                if i % 48 == 0:
                    print(f"  frame {i}/{n}", flush=True)
            await b.close()
        subprocess.run(["ffmpeg", "-v", "quiet", "-y", "-framerate", str(FPS),
                        "-i", str(frames / "f%05d.png"), "-c:v", "libx264",
                        "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p", str(OUT)],
                       check=True)
        print("done:", OUT, OUT.stat().st_size // 1024, "KB", flush=True)

    asyncio.run(main())



if __name__ == "__main__":
    main()
