#!/usr/bin/env python3
"""Kahani ke shots render karo (three.js + Playwright) aur ek lambi video banao.

Har shot = set + duration + camera. Physics se camera ki chaal aur kirdaar ke
kadam ka waqt tay hota hai (physics_core.step_interval).
"""
import asyncio, json, os, subprocess, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import physics_core as PH


def main():
    try:
        from playwright.async_api import async_playwright
    except ImportError as e:
        print(f"{n}: playwright nahi — {e}"); return
    FPS = int(os.environ.get("FPS", "24"))
    W, H = 1280, 720
    HTML = Path(__file__).parent / "scene" / "story.html"
    SHOTS = json.loads(os.environ["SHOTS"])   # [{"set":"village","dur":30}, ...]
    OUT = Path(os.environ.get("OUT", "story.mp4"))

    async def main():
        tmp = Path("/tmp/shots"); tmp.mkdir(exist_ok=True)
        parts = []
        async with async_playwright() as p:
            b = await p.chromium.launch(args=["--use-gl=swiftshader","--enable-unsafe-swiftshader",
                                              "--disable-dev-shm-usage","--no-sandbox"])
            for si, shot in enumerate(SHOTS):
                pg = await b.new_page(viewport={"width": W, "height": H})
                await pg.goto(f"file://{HTML.resolve()}?scene={shot['set']}")
                await pg.wait_for_function("window.READY === true", timeout=60000)
                n = int(FPS * float(shot["dur"]))
                d = tmp / f"s{si:02d}"; d.mkdir(exist_ok=True)
                for i in range(n):
                    await pg.evaluate(f"window.setTime({i/FPS})")
                    await pg.screenshot(path=str(d / f"f{i:05d}.png"))
                await pg.close()
                seg = tmp / f"seg{si:02d}.mp4"
                subprocess.run(["ffmpeg","-v","quiet","-y","-framerate",str(FPS),
                                "-i",str(d/"f%05d.png"),"-c:v","libx264","-preset","veryfast",
                                "-crf","20","-pix_fmt","yuv420p",str(seg)],check=True)
                parts.append(str(seg))
                print(f"  shot {si} {shot['set']} {n} frames -> {seg.name}", flush=True)
            await b.close()
        lst = tmp / "list.txt"; lst.write_text("\n".join(f"file '{p}'" for p in parts))
        subprocess.run(["ffmpeg","-v","quiet","-y","-f","concat","-safe","0","-i",str(lst),
                        "-c","copy",str(OUT)],check=True)
        print("done:", OUT, OUT.stat().st_size // 1024, "KB", flush=True)

    asyncio.run(main())



if __name__ == "__main__":
    main()
