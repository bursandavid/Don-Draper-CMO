"""Stage 2: 9:16 starting keyframes made by Nano Banana 3.

FLOW_MODE=revana (default) buys them over the Revana API, so a run needs no one at
the PC. FLOW_MODE=playwright drives Google Flow in a browser; Google refuses
sign-in in an automated browser, so it only works where a session already exists.

  python step2_flow_keyframes.py --login     sign in once; the session stays in ./chrome_profile
  python step2_flow_keyframes.py --inspect   open Flow with Playwright's inspector to fix selectors

Sign-in and human checks are never automated or bypassed: the run stops and says
what to do. FLOW_MODE=manual skips the browser: prompts are written to a file and
you drop keyframe_XX.png next to them.
"""
from __future__ import annotations

import argparse
import base64
import json
import re
import time
from pathlib import Path

from PIL import Image

import step4_seedance as step4
from config import ROOT, Settings, load_settings
from schema import Generation, Plan, Shot
from util import file_hash, fingerprint


class FlowError(RuntimeError):
    pass


class ManualStepRequired(FlowError):
    pass


def load_selectors(path: Path = ROOT / "flow_selectors.json") -> dict[str, list[str]]:
    return {k: v for k, v in json.loads(path.read_text("utf-8")).items() if not k.startswith("_")}


# what each character wears, in words: the prompt writer's clothing must not win over the sheets
OUTFITS = {
    "student": "the outfit shown on their reference sheet",
    "coach": "the outfit shown on their reference sheet",
}


def full_prompt(shot: Shot, plan: Plan, cast: bool = False) -> str:
    ui = plan.brand_ui_profile
    if cast:
        return (f"{shot.keyframe_prompt}\nVertical 9:16. Neutral grey studio with soft light, accent light "
                f"{ui.colors.get('accent')}. No text, captions, watermarks or other brands: the only mark allowed "
                f"is the MyBrand V on the characters' clothing.")
    return (f"{shot.keyframe_prompt}\nVertical 9:16. Colour mood: background {ui.colors.get('bg')}, "
            f"accent light {ui.colors.get('accent')}. No text, captions, logos or watermarks.")


SECOND_PERSON = re.compile(r"\b(coach|trainer|spotter|second (person|athlete)|two (people|athletes))\b", re.I)


def shot_cast(shot: Shot, sheets: list[Path]) -> list[Path]:
    """The coach is sent only for a shot with a second person, or the image model adds one anyway."""
    return [p for p in sheets if p.stem != "coach" or SECOND_PERSON.search(shot.keyframe_prompt)]


def hero_sheets(settings: Settings) -> list[Path]:
    found = [settings.brand_heroes_dir / f"{name}.png" for name in ("student", "coach")]
    return [p for p in found if p.is_file()]


def cast_rule(sheets: list[Path]) -> str:
    if not sheets:
        return "Show an original fictional athlete, never a real person's face."
    roles = {"student": "the person doing the exercise", "coach": "a second person helping or watching"}
    lines = [f"Image {n} is the {p.stem}: use this exact character for {roles[p.stem]} ({OUTFITS[p.stem]})."
             for n, p in enumerate(sheets, 2)]
    return (" ".join(lines) + " These outfits replace any clothing described above. "
            "Image 1 is only a guide to the pose, camera angle, framing, equipment and background: never copy "
            "the body of the person in image 1, even if it looks similar. The whole body, its build and every "
            "muscle shape on the back, chest, arms and legs, comes from the character's sheet. "
            "Each character image is a reference sheet of one person seen from the front, side and back: "
            "draw that person once, never the three views. "
            "Never add a person who is not in image 1.")


def logo_file(plan: Plan, sheets: list[Path]) -> Path | None:
    """The real mark, sent with the characters: from the sheets alone the model draws a V of its own."""
    path = plan.brand_ui_profile.logo_path
    return Path(path) if sheets and path and Path(path).is_file() else None


def logo_rule(number: int) -> str:
    return (f"\nImage {number} is the MyBrand logo. Every logo on the clothing is exactly this mark. "
            "Do not draw any background around it.")


def _done(job_dir: Path, shot: Shot, relative: str) -> None:
    shot.keyframe_path = relative
    shot.keyframe_hash = file_hash(job_dir / relative)


def _write_manual(plan: Plan, job_dir: Path, missing: list[Shot]) -> None:
    lines = [f"# Keyframes for job {plan.job_id}", "",
             "Generate each in Google Flow (9:16), upload the reference frame for composition,",
             "and save the result in this folder under the given name. Then run the same command again.", ""]
    for shot in missing:
        lines += [f"## keyframe_{shot.index:02d}.png (reference: ref_{shot.index:02d}.jpg)", "",
                  full_prompt(shot, plan), ""]
    (job_dir / "shots" / "flow_prompts.md").write_text("\n".join(lines), "utf-8")


class FlowBrowser:
    def __init__(self, settings: Settings, headless: bool | None = None):
        self.settings = settings
        self.headless = settings.flow_headless if headless is None else headless
        self.selectors = load_selectors()

    def __enter__(self):
        from playwright.sync_api import Error, sync_playwright

        self._playwright = sync_playwright().start()
        options = {"user_data_dir": str(self.settings.flow_profile_dir), "headless": self.headless,
                   "viewport": {"width": 1440, "height": 960}, "accept_downloads": True}
        if self.settings.flow_browser_channel:
            options["channel"] = self.settings.flow_browser_channel
        try:
            self.context = self._playwright.chromium.launch_persistent_context(**options)
        except Error as exc:
            self._playwright.stop()
            raise FlowError(f"Could not open the browser (is another run using {self.settings.flow_profile_dir}? "
                            f"is Chrome installed, or set FLOW_BROWSER_CHANNEL= and run "
                            f"'playwright install chromium'): {exc}") from exc
        self.page = self.context.pages[0] if self.context.pages else self.context.new_page()
        self.page.set_default_timeout(20_000)
        return self

    def __exit__(self, *exc):
        self.context.close()
        self._playwright.stop()

    def find(self, key: str, timeout_s: float = 15, required: bool = True):
        deadline = time.time() + timeout_s
        while True:
            for selector in self.selectors.get(key, []):
                locator = self.page.locator(selector).first
                if locator.count() and (key == "upload_input" or locator.is_visible()):
                    return locator
            if time.time() >= deadline:
                break
            self.page.wait_for_timeout(500)
        if required:
            raise FlowError(f"Google Flow: nothing matched '{key}' in flow_selectors.json "
                            f"(tried {self.selectors.get(key)}) at {self.page.url}")
        return None

    def check_access(self):
        url = self.page.url
        if "accounts.google.com" in url or self.find("signed_out", 2, required=False):
            raise FlowError("Not signed in to Google. Run: python step2_flow_keyframes.py --login")
        if "/sorry/" in url or self.page.locator("iframe[src*='recaptcha']:visible").count():
            raise FlowError("Google is asking for a human check. Solve it yourself via --login, then retry.")

    def open_project(self):
        self.page.goto(self.settings.flow_url, wait_until="domcontentloaded", timeout=60_000)
        self.page.wait_for_timeout(3000)
        self.check_access()
        button = self.find("new_project_button", 10, required=False)
        if button:
            button.click()
            self.page.wait_for_timeout(2000)
        self._optional_click("mode_image")
        self._choose("settings_button", None)
        self._choose("model_menu", f"text={self.settings.flow_model_label}")
        self._choose("aspect_menu", "aspect_9_16")

    def _optional_click(self, key: str):
        control = self.find(key, 3, required=False)
        if control:
            control.click()

    def _choose(self, menu_key: str, option: str | None):
        """Opens a menu and picks an option. Menus differ between Flow versions, so a miss is not fatal."""
        menu = self.find(menu_key, 3, required=False)
        if not menu:
            return
        menu.click()
        if option is None:
            return
        if option.startswith("text="):
            choice = self.page.get_by_text(option[5:], exact=False).last
            if choice.count():
                choice.click()
                return
        else:
            choice = self.find(option, 3, required=False)
            if choice:
                choice.click()
                return
        self.page.keyboard.press("Escape")

    def result_sources(self) -> list[str]:
        sources: list[str] = []
        for selector in self.selectors["result_image"]:
            for image in self.page.locator(selector).all():
                src = image.get_attribute("src")
                if src and src not in sources:
                    sources.append(src)
        return sources

    def fetch(self, src: str) -> bytes:
        data = self.page.evaluate(
            """async (src) => {
                 const blob = await (await fetch(src)).blob();
                 return await new Promise((done) => {
                   const reader = new FileReader();
                   reader.onload = () => done(reader.result.split(',')[1]);
                   reader.readAsDataURL(blob);
                 });
               }""", src)
        return base64.b64decode(data)

    def generate(self, prompt: str, reference: Path | None, target: Path):
        self.check_access()
        if reference:
            upload = self.find("upload_input", 3, required=False)
            if upload:
                upload.set_input_files(str(reference))
                self.page.wait_for_timeout(2500)
        before = set(self.result_sources())
        box = self.find("prompt_box")
        box.click()
        box.fill(prompt)
        self.find("generate_button").click()
        deadline = time.time() + self.settings.flow_timeout_s
        while time.time() < deadline:
            self.page.wait_for_timeout(3000)
            self.check_access()
            fresh = [s for s in self.result_sources() if s not in before]
            if fresh:
                self.page.wait_for_timeout(2000)
                save_png(self.fetch(fresh[0]), target)
                return
        raise FlowError(f"Google Flow produced no new image within {self.settings.flow_timeout_s}s "
                        f"(FLOW_TIMEOUT_S; check 'result_image' in flow_selectors.json)")

    def dump(self, debug_dir: Path, label: str):
        debug_dir.mkdir(parents=True, exist_ok=True)
        try:
            self.page.screenshot(path=str(debug_dir / f"{label}.png"))
            (debug_dir / f"{label}.html").write_text(self.page.content(), "utf-8")
        except Exception:
            pass  # the debug dump must never hide the real error


def save_png(data: bytes, target: Path) -> None:
    """Rejects anything that is not a real, reasonably large portrait image."""
    tmp = target.with_suffix(".tmp")
    tmp.write_bytes(data)
    try:
        with Image.open(tmp) as image:
            width, height = image.size
            if width < 500 or height <= width:
                raise FlowError(f"Flow returned a {width}x{height} image; expected a portrait 9:16 keyframe")
            image.convert("RGB").save(target, "PNG")
    finally:
        tmp.unlink(missing_ok=True)


def revana_keyframes(plan: Plan, job_dir: Path, settings: Settings, missing: list[Shot], save, progress,
                     transport=None, sleep=time.sleep, quote_only: bool = False) -> float:
    """Quote, check the job's spending cap, then buy. Same money rules as the video stage."""
    client = step4.Client(settings, transport, sleep)
    orders, planned = {}, 0.0
    every_sheet, sheet_urls = hero_sheets(settings), {}
    for shot in missing:
        sheets = shot_cast(shot, every_sheet)
        prompt = (full_prompt(shot, plan, bool(sheets)) + "\nKeep the composition and pose of the first image. "
                  + cast_rule(sheets))
        logo = logo_file(plan, sheets)
        if logo:
            prompt += logo_rule(len(sheets) + 2)
            sheets = [*sheets, logo]
        digest = fingerprint(prompt, file_hash(job_dir / shot.frame_path), *[file_hash(p) for p in sheets])
        if shot.keyframe_generation.input_hash != digest:
            shot.keyframe_generation = Generation(input_hash=digest)
        gen = shot.keyframe_generation
        if gen.generation_id or gen.status == "submitting":
            continue  # already bought, or a purchase to resend as it was
        progress(f"quote image {shot.index}/{len(plan.shots)}")
        for p in sheets:
            if p not in sheet_urls:
                sheet_urls[p] = client.upload(p, "image/png")
        payload = {"model": settings.revana_image_model, "input": {
            "prompt": prompt, "aspect_ratio": "9:16", "resolution": settings.revana_image_resolution,
            "image_urls": [client.upload(job_dir / shot.frame_path, "image/jpeg"), *[sheet_urls[p] for p in sheets]]}}
        orders[shot.index] = (payload, client.quote(payload))
        planned += orders[shot.index][1]
    if orders:
        progress(f"Revana images: ${planned:.2f} for {len(orders)} shot(s)")
    if quote_only:
        return planned
    step4._check_cap(plan, planned, settings)

    for shot in missing:
        relative = f"shots/keyframe_{shot.index:02d}.png"
        download = job_dir / f"shots/keyframe_{shot.index:02d}.download"
        progress(f"image {shot.index}/{len(plan.shots)}")
        step4._run_one(client, plan, shot, shot.keyframe_generation, download, orders.get(shot.index),
                       save, progress, kind="img-")
        save_png(download.read_bytes(), job_dir / relative)
        download.unlink()
        _done(job_dir, shot, relative)
        save()
    return planned


def generate_keyframes(plan: Plan, job_dir: Path, settings: Settings, save=lambda: None,
                       progress=lambda message: None, transport=None, sleep=time.sleep) -> None:
    missing = []
    for shot in plan.shots:
        relative = f"shots/keyframe_{shot.index:02d}.png"
        if (job_dir / relative).exists():
            _done(job_dir, shot, relative)
        else:
            missing.append(shot)
    if not missing:
        save()
        return
    if settings.flow_mode == "revana":
        revana_keyframes(plan, job_dir, settings, missing, save, progress, transport, sleep)
        return
    if settings.flow_mode == "manual":
        _write_manual(plan, job_dir, missing)
        raise ManualStepRequired(f"Add {len(missing)} keyframe(s) to {job_dir / 'shots'} "
                                 f"(prompts in flow_prompts.md), then run the same command again")

    with FlowBrowser(settings) as flow:
        flow.open_project()
        for shot in missing:
            relative = f"shots/keyframe_{shot.index:02d}.png"
            reference = job_dir / shot.frame_path if settings.flow_upload_reference and shot.frame_path else None
            for attempt in range(1, settings.flow_retries + 2):
                progress(f"keyframe {shot.index}/{len(plan.shots)} (try {attempt})")
                try:
                    flow.generate(full_prompt(shot, plan), reference, job_dir / relative)
                    break
                except Exception as exc:
                    flow.dump(job_dir / "debug", f"keyframe_{shot.index:02d}_try{attempt}")
                    if attempt > settings.flow_retries or "signed in" in str(exc) or "human check" in str(exc):
                        raise FlowError(f"shot {shot.index}: {exc}") from exc
                    flow.open_project()
            _done(job_dir, shot, relative)
            save()


def main(argv=None):
    parser = argparse.ArgumentParser(description="Google Flow helper")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--login", action="store_true", help="sign in by hand, once")
    group.add_argument("--inspect", action="store_true", help="open Flow with the Playwright inspector")
    args = parser.parse_args(argv)
    settings = load_settings()
    with FlowBrowser(settings, headless=False) as flow:
        flow.page.goto(settings.flow_url, wait_until="domcontentloaded", timeout=60_000)
        if args.inspect:
            flow.page.pause()
        else:
            input("Sign in to Google in the opened window, open Flow, then press Enter here... ")
            print(f"Session saved in {settings.flow_profile_dir}")


if __name__ == "__main__":
    main()
