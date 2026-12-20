"""Headless replay renderer: a "duel-replay/1" JSONL replay -> an H.264 MP4 of the 2D viewer (viewer/duel.html).

The video is the same page a person opens in the browser, so what Wolfe reviews and what he scrubs are one drawing
code. Headless Chromium (Playwright) loads duel.html, the page's window.Review hook (end of viewer/duel.js) takes the
replay text, and the renderer steps it frame by frame in rising tick order, screenshots each frame and pipes the
images to ffmpeg. Nothing depends on wall time, so a video is a pure function of (replay, fps, speed, size).

    frame j of the video shows tick round(j * speed * 1000 / fps / tick_ms)   (clamped to the last tick)
    the last tick is held for `hold_s` seconds, so the result stays on screen
    a frame whose tick equals the previous frame's reuses the previous image (no capture)

The page is served from the sim tree through a request route (no HTTP server, no port): viewer/, data/rules/
(key auras, pets, heals) and the optional local icons/ folder (/api/icons lists it, as tools/dashboard.py does).

Needs: `uv pip install playwright`, `python -m playwright install --only-shell chromium`, ffmpeg with libx264.
Agent Note: .agents/notes/implemented/process/2026-12-20-match-review-videos.md
"""
from __future__ import annotations

import asyncio
import json
import math
import mimetypes
import shutil
import time
from dataclasses import dataclass
from pathlib import Path

SIM_ROOT = Path(__file__).resolve().parents[2]
ORIGIN = "http://review.invalid"
PAGE = f"{ORIGIN}/viewer/duel.html"


@dataclass
class RenderStats:
    video_path: Path
    frames: int          # video frames written
    captures: int        # screenshots taken (frames that showed a new tick)
    duration_s: float    # video length
    match_s: float       # game time covered
    wall_s: float        # time this render took
    bytes: int


def video_frame_ticks(n_ticks: int, tick_ms: float, fps: int, speed: float, hold_s: float) -> list[int]:
    """The tick index shown by each video frame (see the module docstring)."""
    if n_ticks < 1 or fps <= 0 or speed <= 0:
        raise ValueError(f"bad render timing: n_ticks={n_ticks} fps={fps} speed={speed}")
    game_ms_per_frame = speed * 1000.0 / fps
    last = n_ticks - 1
    n_play = int(math.floor(last * tick_ms / game_ms_per_frame)) + 1
    ticks = [min(last, int(round(j * game_ms_per_frame / tick_ms))) for j in range(n_play)]
    return ticks + [last] * int(round(hold_s * fps))


def ffmpeg_cmd(out: Path, fps: int, crf: int, threads: int, image_codec: str) -> list[str]:
    ff = shutil.which("ffmpeg")
    if ff is None:
        raise FileNotFoundError("ffmpeg not found on PATH (the renderer needs ffmpeg with libx264)")
    return [ff, "-hide_banner", "-loglevel", "error", "-y",
            "-f", "image2pipe", "-framerate", str(fps), "-c:v", image_codec, "-i", "-",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", str(crf), "-tune", "animation",
            "-pix_fmt", "yuv420p", "-threads", str(threads), "-movflags", "+faststart", str(out)]


class Renderer:
    """One headless Chromium for many renders. Use as `async with Renderer() as r: await r.render(...)`.
    Several render() calls may run at once (one page each)."""

    def __init__(self, width: int = 1280, height: int = 720, crf: int = 26, ffmpeg_threads: int = 2,
                 jpeg_quality: int = 90, hold_s: float = 1.5, sim_root: Path = SIM_ROOT):
        self.width, self.height, self.crf, self.ffmpeg_threads = width, height, crf, ffmpeg_threads
        self.jpeg_quality, self.hold_s, self.root = jpeg_quality, hold_s, Path(sim_root)
        self._pw = self._browser = self._ctx = None
        icons = self.root / "icons"
        self._icons = sorted({p.stem for p in icons.iterdir() if p.is_file()
                              and p.suffix.lower() in (".jpg", ".png", ".webp")}) if icons.is_dir() else []

    async def __aenter__(self) -> "Renderer":
        from playwright.async_api import async_playwright
        self._pw = await async_playwright().start()
        # no frame-rate limit: a screenshot then waits for its own paint only (33 -> 25 ms a frame on the 3070 box)
        self._browser = await self._pw.chromium.launch(headless=True, args=[
            "--disable-gpu", "--disable-frame-rate-limit", "--disable-gpu-vsync", "--hide-scrollbars", "--mute-audio",
            "--no-first-run"])
        self._ctx = await self._browser.new_context(viewport={"width": self.width, "height": self.height},
                                                    device_scale_factor=1)
        await self._ctx.route(f"{ORIGIN}/**", self._serve)
        return self

    async def __aexit__(self, *exc) -> None:
        for x in (self._ctx, self._browser):
            if x is not None:
                await x.close()
        if self._pw is not None:
            await self._pw.stop()

    async def _serve(self, route) -> None:
        path = route.request.url[len(ORIGIN):].split("?", 1)[0].split("#", 1)[0]
        if path == "/api/icons":
            return await route.fulfill(status=200, content_type="application/json", body=json.dumps(self._icons))
        f = (self.root / path.lstrip("/")).resolve()
        if self.root not in f.parents or not f.is_file():
            return await route.fulfill(status=404, body="not found")
        ctype = mimetypes.guess_type(f.name)[0] or "application/octet-stream"
        await route.fulfill(status=200, content_type=ctype, body=f.read_bytes())

    async def render(self, replay_text: str, out: Path, label: str = "", fps: int = 30, speed: float = 2.0) -> RenderStats:
        """Render one replay (its JSONL text) to `out` (.mp4). Raises on any page error, ffmpeg error or empty output."""
        t0 = time.perf_counter()
        out = Path(out)
        out.parent.mkdir(parents=True, exist_ok=True)
        tmp = out.with_name(out.stem + ".part.mp4")
        page = await self._ctx.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(f"page error: {e}"))
        ff = None
        try:
            await page.goto(PAGE, wait_until="load")
            meta = await page.evaluate("([t, l]) => Review.load(t, l)", [replay_text, label])
            if errors:
                raise RuntimeError("; ".join(errors))
            ticks = video_frame_ticks(int(meta["frames"]), float(meta["tick_ms"]), fps, speed, self.hold_s)
            cdp = await self._ctx.new_cdp_session(page)
            ff = await asyncio.create_subprocess_exec(*ffmpeg_cmd(tmp, fps, self.crf, self.ffmpeg_threads, "mjpeg"),
                                                      stdin=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
            shown, img, captures = -1, b"", 0
            for i in ticks:
                if i != shown:
                    await page.evaluate("i => Review.show(i)", i)
                    shot = await cdp.send("Page.captureScreenshot", {"format": "jpeg", "quality": self.jpeg_quality,
                                                                     "optimizeForSpeed": True})
                    img = _b64(shot["data"])
                    shown, captures = i, captures + 1
                    if errors:
                        raise RuntimeError("; ".join(errors))
                ff.stdin.write(img)
                await ff.stdin.drain()
            ff.stdin.close()
            err = (await ff.stderr.read()).decode(errors="replace")
            if await ff.wait() != 0:
                raise RuntimeError(f"ffmpeg exited with {ff.returncode}: {err.strip()}")
            ff = None
            if not tmp.is_file() or tmp.stat().st_size == 0:
                raise RuntimeError(f"ffmpeg wrote no video to {tmp}")
            tmp.replace(out)
        finally:
            if ff is not None and ff.returncode is None:
                ff.kill()
                await ff.wait()
            tmp.unlink(missing_ok=True)
            await page.close()
        return RenderStats(video_path=out, frames=len(ticks), captures=captures, duration_s=len(ticks) / fps,
                           match_s=(int(meta["frames"]) - 1) * float(meta["tick_ms"]) / 1000.0,
                           wall_s=time.perf_counter() - t0, bytes=out.stat().st_size)


def _b64(s: str) -> bytes:
    import base64
    return base64.b64decode(s)


def render_file(replay: Path, out: Path, label: str = "", fps: int = 30, speed: float = 2.0, **kw) -> RenderStats:
    """Synchronous one-shot render of a replay file (the CLI and the tests)."""
    async def go():
        async with Renderer(**kw) as r:
            return await r.render(Path(replay).read_text(encoding="utf-8"), out, label, fps, speed)
    return asyncio.run(go())
