import argparse
import ctypes
import os
import re
import subprocess
import time
import winsound
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np
import pandas as pd
import pyautogui
import pygetwindow as gw
import pyperclip
from PIL import Image

import screen_config as cfg


pyautogui.FAILSAFE = True
pyautogui.PAUSE = 0.12

SCALES = (0.75, 0.85, 1.0, 1.15, 1.3)
SW_RESTORE = 9
SW_MAXIMIZE = 3
TESSERACT_CONFIGURED = False


def extract_pincodes_from_frame(df: pd.DataFrame) -> list[str]:
    values = df.astype(str).stack()
    return (
        values.str.extract(r"(\d{6})", expand=False)
        .dropna()
        .drop_duplicates()
        .tolist()
    )


def load_pincodes(limit: int | None = None) -> list[str]:
    input_path = Path(cfg.INPUT_FILE)
    if not input_path.exists():
        raise FileNotFoundError(f"Input file not found: {input_path}")

    if input_path.suffix.lower() in {".xlsx", ".xls"}:
        df = pd.read_excel(input_path, dtype=str)
    else:
        df = pd.read_csv(input_path, dtype=str)

    if cfg.PINCODE_COLUMN in df.columns:
        pincodes = (
            df[cfg.PINCODE_COLUMN]
            .dropna()
            .astype(str)
            .str.extract(r"(\d{6})", expand=False)
            .dropna()
            .drop_duplicates()
            .tolist()
        )
    else:
        pincodes = extract_pincodes_from_frame(df)
        if not pincodes and input_path.suffix.lower() not in {".xlsx", ".xls"}:
            headerless_df = pd.read_csv(input_path, dtype=str, header=None)
            pincodes = extract_pincodes_from_frame(headerless_df)

    if not pincodes:
        raise ValueError(
            f"Input file must contain column '{cfg.PINCODE_COLUMN}' or any 6-digit pincode."
        )

    return pincodes[:limit] if limit else pincodes


def focus_chrome() -> bool:
    if focus_chrome_with_winapi():
        return True

    windows = []
    for window in gw.getAllWindows():
        title = (window.title or "").strip()
        if not title:
            continue
        if any(keyword.lower() in title.lower() for keyword in cfg.CHROME_TITLE_KEYWORDS):
            windows.append(window)

    if not windows:
        print("  [focus] Chrome window not found. Open Chrome, login to Swiggy, and try again.")
        return False

    last_error = ""
    for window in windows:
        try:
            if window.isMinimized:
                window.restore()
            window.activate()
            time.sleep(1.0)
            try:
                window.maximize()
                time.sleep(0.5)
            except Exception:
                pass
            print(f"  [focus] Active window: {window.title}")
            return True
        except Exception as exc:
            last_error = str(exc)
            continue

    print(f"  [focus] pygetwindow could not activate Chrome: {last_error}")
    return focus_chrome_with_powershell()


def focus_chrome_with_winapi() -> bool:
    user32 = ctypes.windll.user32
    hwnds: list[int] = []

    enum_proc = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

    def callback(hwnd, _):
        length = user32.GetWindowTextLengthW(hwnd)
        if length <= 0 or not user32.IsWindowVisible(hwnd):
            return True
        buffer = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buffer, length + 1)
        title = buffer.value
        if "Google Chrome" in title:
            hwnds.append(int(hwnd))
        return True

    user32.EnumWindows(enum_proc(callback), 0)
    for hwnd in hwnds:
        try:
            user32.ShowWindow(hwnd, SW_RESTORE)
            time.sleep(0.2)
            user32.ShowWindow(hwnd, SW_MAXIMIZE)
            time.sleep(0.2)
            user32.BringWindowToTop(hwnd)
            user32.SetForegroundWindow(hwnd)
            time.sleep(1.0)
            print("  [focus] Activated Chrome using Windows API")
            return True
        except Exception:
            continue
    return False


def focus_chrome_with_powershell() -> bool:
    commands = [
        "(New-Object -ComObject WScript.Shell).AppActivate('Google Chrome')",
        "(New-Object -ComObject WScript.Shell).AppActivate('Instamart')",
        "(New-Object -ComObject WScript.Shell).AppActivate('Swiggy')",
    ]
    for command in commands:
        try:
            completed = subprocess.run(
                ["powershell", "-NoProfile", "-Command", command],
                capture_output=True,
                text=True,
                timeout=5,
            )
            if completed.returncode == 0 and "True" in completed.stdout:
                time.sleep(1.0)
                print("  [focus] Activated Chrome using PowerShell fallback")
                return True
        except Exception:
            continue
    print("  [focus] Chrome window not activated. Click Chrome manually, then rerun.")
    return False


def scaled_point(name: str) -> tuple[int, int]:
    base_w, base_h = cfg.BASE_SCREEN_SIZE
    screen_w, screen_h = pyautogui.size()
    x, y = cfg.COORDS[name]
    return round(x * screen_w / base_w), round(y * screen_h / base_h)


def click_point(name: str, label: str | None = None) -> None:
    x, y = scaled_point(name)
    print(f"  [coord] clicking {label or name} at {x},{y}")
    pyautogui.click(x, y)


def find_template_in_image(
    image: Image.Image,
    template_name: str,
    threshold: float,
    region: tuple[int, int, int, int] | None = None,
) -> tuple[int, int, float] | None:
    template_path = cfg.TEMPLATES_DIR / template_name
    if not template_path.exists():
        return None

    offset_x = 0
    offset_y = 0
    if region is not None:
        screen_w, screen_h = image.size
        base_w, base_h = cfg.BASE_SCREEN_SIZE
        left, top, right, bottom = region
        left = round(left * screen_w / base_w)
        top = round(top * screen_h / base_h)
        right = round(right * screen_w / base_w)
        bottom = round(bottom * screen_h / base_h)
        image = image.crop((left, top, right, bottom))
        offset_x = left
        offset_y = top

    gray_image = cv2.cvtColor(np.array(image), cv2.COLOR_RGB2GRAY)
    template = cv2.imread(str(template_path), cv2.IMREAD_GRAYSCALE)
    if template is None:
        return None

    best: tuple[int, int, float, tuple[int, int]] | None = None
    for scale in SCALES:
        resized = cv2.resize(template, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
        th, tw = resized.shape[:2]
        ih, iw = gray_image.shape[:2]
        if th >= ih or tw >= iw:
            continue
        result = cv2.matchTemplate(gray_image, resized, cv2.TM_CCOEFF_NORMED)
        _, max_val, _, max_loc = cv2.minMaxLoc(result)
        if best is None or max_val > best[2]:
            best = (max_loc[0], max_loc[1], float(max_val), (tw, th))

    if best is None or best[2] < threshold:
        return None
    left, top, confidence, (tw, th) = best
    return offset_x + left + tw // 2, offset_y + top + th // 2, confidence


def find_template_matches_in_image(
    image: Image.Image,
    template_name: str,
    threshold: float,
    region: tuple[int, int, int, int] | None = None,
) -> list[tuple[int, int, float]]:
    template_path = cfg.TEMPLATES_DIR / template_name
    if not template_path.exists():
        return []

    offset_x = 0
    offset_y = 0
    if region is not None:
        screen_w, screen_h = image.size
        base_w, base_h = cfg.BASE_SCREEN_SIZE
        left, top, right, bottom = region
        left = round(left * screen_w / base_w)
        top = round(top * screen_h / base_h)
        right = round(right * screen_w / base_w)
        bottom = round(bottom * screen_h / base_h)
        image = image.crop((left, top, right, bottom))
        offset_x = left
        offset_y = top

    gray_image = cv2.cvtColor(np.array(image), cv2.COLOR_RGB2GRAY)
    template = cv2.imread(str(template_path), cv2.IMREAD_GRAYSCALE)
    if template is None:
        return []

    matches: list[tuple[int, int, float]] = []
    for scale in SCALES:
        resized = cv2.resize(template, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
        th, tw = resized.shape[:2]
        ih, iw = gray_image.shape[:2]
        if th >= ih or tw >= iw:
            continue
        result = cv2.matchTemplate(gray_image, resized, cv2.TM_CCOEFF_NORMED)
        ys, xs = np.where(result >= threshold)
        for x, y in zip(xs, ys):
            confidence = float(result[y, x])
            matches.append((offset_x + x + tw // 2, offset_y + y + th // 2, confidence))

    matches.sort(key=lambda item: item[2], reverse=True)
    deduped: list[tuple[int, int, float]] = []
    for x, y, confidence in matches:
        if any(abs(x - kept_x) <= 80 and abs(y - kept_y) <= 45 for kept_x, kept_y, _ in deduped):
            continue
        deduped.append((x, y, confidence))
    return deduped


def click_template_or_point(action_name: str) -> bool:
    action = cfg.TEMPLATE_ACTIONS[action_name]
    screen = pyautogui.screenshot()
    match = find_template_in_image(
        screen,
        action["template"],
        action["threshold"],
        action.get("region"),
    )
    if match:
        x, y, confidence = match
        print(f"  [vision] clicking {action_name} via {action['template']} ({confidence:.2f})")
        pyautogui.click(x, y)
        return True

    print(f"  [vision] {action['template']} not found, using coordinate fallback")
    click_point(action["fallback"], action_name)
    return False


def paste_text(text: str) -> None:
    pyperclip.copy(str(text))
    pyautogui.hotkey("ctrl", "v")


def clear_and_paste(text: str) -> None:
    pyautogui.hotkey("ctrl", "a")
    pyautogui.press("backspace")
    paste_text(text)


def navigate(url: str) -> None:
    pyautogui.hotkey("ctrl", "l")
    paste_text(url)
    pyautogui.press("enter")
    time.sleep(cfg.WAIT["page_load"])
    wait_for_screen_settle()


def wait_for_screen_settle(max_wait: float = 5.0, interval: float = 0.7) -> None:
    start = time.monotonic()
    previous = screenshot_content()
    while time.monotonic() - start < max_wait:
        time.sleep(interval)
        current = screenshot_content()
        if frame_difference(previous, current) <= cfg.SCROLL["same_frame_threshold"]:
            return
        previous = current


def screenshot_content() -> Image.Image:
    shot = pyautogui.screenshot()
    return crop_content(shot)


def crop_content(image: Image.Image) -> Image.Image:
    w, h = image.size
    crop = cfg.CONTENT_CROP
    left = crop["left"]
    top = crop["top"]
    right = w - crop["right_margin"]
    bottom = h - crop["bottom_margin"]
    return image.crop((left, top, right, bottom))


def frame_difference(a: Image.Image, b: Image.Image) -> float:
    arr_a = cv2.cvtColor(np.array(a), cv2.COLOR_RGB2GRAY)
    arr_b = cv2.cvtColor(np.array(b), cv2.COLOR_RGB2GRAY)
    if arr_a.shape != arr_b.shape:
        return 999.0
    return float(np.mean(cv2.absdiff(arr_a, arr_b)))


def image_signature(image: Image.Image) -> tuple[int, ...]:
    small = image.convert("L").resize((8, 8), Image.Resampling.LANCZOS)
    arr = np.array(small, dtype=np.float32)
    median = float(np.median(arr))
    return tuple(int(value >= median) for value in arr.flatten())


def product_match_signature(screen: Image.Image, x: int, y: int) -> tuple[int, ...]:
    width, height = screen.size
    crop = screen.crop(
        (
            max(0, x - 220),
            max(0, y - 220),
            min(width, x + 460),
            min(height, y + 120),
        )
    )
    return image_signature(crop)


def focus_scrollable_area() -> None:
    x, y = scaled_point("scroll_focus")
    jiggle = cfg.SCROLL.get("focus_jiggle_px", 0)
    pyautogui.moveTo(x, y)
    pyautogui.click(x, y)
    if jiggle:
        pyautogui.moveRel(jiggle, 0)
        pyautogui.moveRel(-jiggle, 0)
    time.sleep(0.2)


def scroll_down_until_moved(before: Image.Image | None = None) -> tuple[bool, float]:
    before = before or screenshot_content()
    focus_scrollable_area()

    attempts = (
        ("wheel", lambda: pyautogui.scroll(cfg.SCROLL["wheel_clicks"])),
        ("wheel_2", lambda: pyautogui.scroll(cfg.SCROLL["wheel_clicks"])),
        ("pagedown", lambda: pyautogui.press("pagedown")),
        ("space", lambda: pyautogui.press("space")),
    )
    last_diff = 0.0
    for label, action in attempts:
        action()
        time.sleep(cfg.WAIT["after_scroll"])
        after = screenshot_content()
        last_diff = frame_difference(before, after)
        print(f"  [scroll] {label} movement diff={last_diff:.2f}")
        if last_diff > cfg.SCROLL["same_frame_threshold"]:
            return True, last_diff
        before = after
    return False, last_diff


def scroll_listing_down() -> tuple[bool, float]:
    before = screenshot_content()
    focus_scrollable_area()

    for _ in range(2):
        pyautogui.scroll(cfg.SCROLL["listing_wheel_clicks"])
        time.sleep(0.15)
    for _ in range(cfg.SCROLL["listing_page_down_repeats"]):
        pyautogui.press("pagedown")
        time.sleep(0.15)

    time.sleep(cfg.WAIT["after_scroll"])
    after = screenshot_content()
    last_diff = frame_difference(before, after)
    print(f"  [listing-scroll] combined movement diff={last_diff:.2f}")
    if last_diff > cfg.SCROLL["listing_move_threshold"]:
        return True, last_diff

    pyautogui.press("space")
    time.sleep(cfg.WAIT["after_scroll"])
    after = screenshot_content()
    last_diff = frame_difference(before, after)
    print(f"  [listing-scroll] space movement diff={last_diff:.2f}")
    if last_diff > cfg.SCROLL["listing_move_threshold"]:
        return True, last_diff
    return False, last_diff


def estimate_vertical_overlap(previous: Image.Image, current: Image.Image) -> int:
    prev_gray = cv2.cvtColor(np.array(previous), cv2.COLOR_RGB2GRAY)
    curr_gray = cv2.cvtColor(np.array(current), cv2.COLOR_RGB2GRAY)
    max_overlap = min(cfg.SCROLL["dynamic_overlap_max"], previous.height - 1, current.height - 1)
    min_overlap = min(cfg.SCROLL["dynamic_overlap_min"], max_overlap)
    best_overlap = min(max_overlap, cfg.SCROLL["overlap_px"])
    best_score = float("inf")

    for overlap in range(min_overlap, max_overlap + 1, 10):
        prev_strip = prev_gray[-overlap:, :]
        curr_strip = curr_gray[:overlap, :]
        score = float(np.mean(cv2.absdiff(prev_strip, curr_strip)))
        if score < best_score:
            best_score = score
            best_overlap = overlap
    return best_overlap


def classify_frame_status(frame: Image.Image) -> tuple[str, int, int]:
    arr = np.array(frame)
    hsv = cv2.cvtColor(arr, cv2.COLOR_RGB2HSV)

    # Swiggy now renders both blue plus buttons on listing cards and blue ADD
    # buttons on product pages. Count compact blue controls as availability.
    blue_mask = cv2.inRange(hsv, (95, 70, 70), (130, 255, 255))
    blue_mask = cv2.morphologyEx(
        blue_mask,
        cv2.MORPH_CLOSE,
        cv2.getStructuringElement(cv2.MORPH_RECT, (9, 5)),
    )
    blue_component_count, _, blue_stats, _ = cv2.connectedComponentsWithStats(blue_mask)
    add_like_count = 0
    for idx in range(1, blue_component_count):
        x, y, width, height, area = blue_stats[idx]
        if (
            25 <= area <= 2600
            and 16 <= width <= 120
            and 8 <= height <= 60
            and frame.height * 0.08 <= y <= frame.height * 0.90
        ):
            add_like_count += 1

    # Older Swiggy variants used green ADD text. Product images and graphics can
    # be green too, so count only small, button-like connected components.
    green_mask = cv2.inRange(hsv, (35, 60, 60), (95, 255, 255))
    component_count, _, stats, _ = cv2.connectedComponentsWithStats(green_mask)
    for idx in range(1, component_count):
        x, y, width, height, area = stats[idx]
        aspect = width / max(height, 1)
        if (
            80 <= area <= 500
            and 18 <= width <= 50
            and 6 <= height <= 20
            and 1.4 <= aspect <= 5.0
            and frame.height * 0.10 <= y <= frame.height * 0.85
        ):
            add_like_count += 1

    # Product cards and disabled controls create large light-gray regions.
    gray_mask = cv2.inRange(hsv, (0, 0, 150), (180, 45, 245))
    gray_pixels = int(cv2.countNonZero(gray_mask))

    if add_like_count >= cfg.AVAILABILITY["add_button_min_count"]:
        return "Available", add_like_count, gray_pixels
    return "No product or service message visible", add_like_count, gray_pixels


def crop_listing_card(screen: Image.Image, x: int, y: int) -> Image.Image:
    width, height = screen.size
    return screen.crop(
        (
            max(0, x - 55),
            max(0, y - 330),
            min(width, x + 460),
            min(height, y + 185),
        )
    )


def classify_listing_card(card: Image.Image) -> tuple[str, int, int, int, str]:
    sold_out_matches = find_template_matches_in_image(
        card,
        "sold_out_label.png",
        cfg.AVAILABILITY["sold_out_threshold"],
    )
    status, add_buttons, gray_pixels = classify_frame_status(card)
    if sold_out_matches:
        return (
            "Out of stock / unavailable",
            add_buttons,
            gray_pixels,
            len(sold_out_matches),
            "Sold out label visible on listing card",
        )
    if status == "Available":
        return (
            "Available",
            add_buttons,
            gray_pixels,
            0,
            "Blue plus/ADD button visible on listing card",
        )
    return (
        "Review",
        add_buttons,
        gray_pixels,
        0,
        "No sold-out label or add button detected on listing card",
    )


def find_blue_add_button_centers(screen: Image.Image) -> list[tuple[int, int, float]]:
    arr = np.array(screen)
    hsv = cv2.cvtColor(arr, cv2.COLOR_RGB2HSV)
    mask = cv2.inRange(hsv, (95, 70, 70), (130, 255, 255))
    mask = cv2.morphologyEx(
        mask,
        cv2.MORPH_CLOSE,
        cv2.getStructuringElement(cv2.MORPH_RECT, (9, 5)),
    )
    component_count, _, stats, centroids = cv2.connectedComponentsWithStats(mask)
    centers: list[tuple[int, int, float]] = []
    for idx in range(1, component_count):
        x, y, width, height, area = stats[idx]
        cx, cy = centroids[idx]
        if (
            120 <= area <= 2600
            and 20 <= width <= 60
            and 20 <= height <= 60
            and 330 <= x <= 1450
            and 250 <= y <= 920
        ):
            centers.append((round(float(cx)), round(float(cy)), 1.0))
    centers.sort(key=lambda item: (item[1], item[0]))
    return centers


def find_listing_card_targets(
    screen: Image.Image,
    collection_mode: bool = True,
) -> list[tuple[int, int, float, str]]:
    targets: list[tuple[int, int, float, str]] = []

    for x, y, confidence, template_name in find_visible_skinq_matches(screen):
        targets.append((x, y, confidence, template_name))

    if collection_mode:
        for x, y, confidence in find_blue_add_button_centers(screen):
            # The blue plus button sits near the upper-right of each listing card.
            # The product title starts roughly one card-width to the left and lower.
            targets.append((x - 390, y + 170, confidence, "blue_add_button"))

        for x, y, confidence in find_template_matches_in_image(
            screen,
            "sold_out_label.png",
            cfg.AVAILABILITY["sold_out_threshold"],
            (330, 250, 1450, 950),
        ):
            targets.append((x, y + 35, confidence, "sold_out_label.png"))

    targets.sort(key=lambda item: (item[1], item[0], -item[2]))
    deduped: list[tuple[int, int, float, str]] = []
    for x, y, confidence, source in targets:
        if any(abs(x - kept_x) <= 170 and abs(y - kept_y) <= 95 for kept_x, kept_y, _, _ in deduped):
            continue
        deduped.append((x, y, confidence, source))
    return deduped


def stitch_frames(frames: list[Image.Image]) -> Image.Image:
    if not frames:
        raise ValueError("No frames to stitch")

    width = max(frame.width for frame in frames)
    overlaps = [0]
    for previous, current in zip(frames, frames[1:]):
        overlaps.append(estimate_vertical_overlap(previous, current))

    height = frames[0].height + sum(
        max(1, frame.height - overlap) for frame, overlap in zip(frames[1:], overlaps[1:])
    )
    stitched = Image.new("RGB", (width, height), "white")

    y = 0
    stitched.paste(frames[0].convert("RGB"), (0, y))
    y += frames[0].height
    for frame, overlap in zip(frames[1:], overlaps[1:]):
        cropped = frame.crop((0, min(overlap, frame.height - 1), frame.width, frame.height))
        stitched.paste(cropped.convert("RGB"), (0, y))
        y += cropped.height
    return stitched


def clean_ocr_line(text: str) -> str:
    text = re.sub(r"\s+", " ", text).strip(" -|:.,")
    return text


def is_product_name_line(text: str) -> bool:
    lowered = text.lower()
    if len(text) < 8:
        return False
    if any(word in lowered for word in ("mins", "off", "add", "₹", "rs.", "free delivery")):
        return False
    if re.fullmatch(r"[\d\s./%+-]+", text):
        return False
    return any(char.isalpha() for char in text)


def configure_tesseract(pytesseract_module) -> None:
    global TESSERACT_CONFIGURED
    if TESSERACT_CONFIGURED:
        return

    candidates = [
        os.environ.get("TESSERACT_CMD", ""),
        r"C:\Program Files\Tesseract-OCR\tesseract.exe",
        r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
    ]
    for candidate in candidates:
        if candidate and Path(candidate).exists():
            pytesseract_module.pytesseract.tesseract_cmd = candidate
            break
    TESSERACT_CONFIGURED = True


def ocr_image_text(image: Image.Image, config: str = "--psm 6") -> tuple[str, str]:
    try:
        import pytesseract
    except Exception:
        return "", "OCR not installed"
    configure_tesseract(pytesseract)

    try:
        text = pytesseract.image_to_string(image, config=config)
    except Exception as exc:
        return "", f"OCR failed: {exc}"
    return text, "OCR checked"


def extract_product_name_from_crop(crop: Image.Image) -> tuple[str, str]:
    text, note = ocr_image_text(crop)
    if not text:
        return "", note

    lines = [clean_ocr_line(line) for line in text.splitlines()]
    candidates = [line for line in lines if is_product_name_line(line)]
    if not candidates:
        return "", note

    product_lines: list[str] = []
    for line in candidates:
        lowered = line.lower()
        if lowered.startswith("skinq") or product_lines:
            product_lines.append(line)
        if len(" ".join(product_lines)) >= 140:
            break

    name = " ".join(product_lines or candidates[:2])
    name = re.sub(r"\s+", " ", name).strip()
    return name, note


def extract_product_name_near_match(screen: Image.Image, x: int, y: int) -> tuple[str, str]:
    width, height = screen.size
    crop = screen.crop(
        (
            max(0, x - 30),
            max(0, y - 20),
            min(width, x + 520),
            min(height, y + 95),
        )
    )
    return extract_product_name_from_crop(crop)


def extract_product_name_from_page_header(screen: Image.Image) -> tuple[str, str]:
    width, _ = screen.size
    crop = screen.crop((360, 185, min(width, 1550), 255))
    return extract_product_name_from_crop(crop)


def extract_out_of_stock_products(frames: list[Image.Image]) -> tuple[list[str], str, int]:
    try:
        import pytesseract
        from pytesseract import Output
    except Exception:
        return [], "OCR not installed", 0
    configure_tesseract(pytesseract)

    found: list[str] = []
    stock_words = ("out of stock", "sold out", "unavailable")
    stock_label_count = 0

    for frame in frames:
        try:
            data = pytesseract.image_to_data(frame, output_type=Output.DICT)
        except Exception as exc:
            return [], f"OCR failed: {exc}", 0

        lines: dict[tuple[int, int, int], dict[str, object]] = {}
        for idx, raw_text in enumerate(data.get("text", [])):
            text = clean_ocr_line(raw_text)
            if not text:
                continue
            key = (
                data["block_num"][idx],
                data["par_num"][idx],
                data["line_num"][idx],
            )
            entry = lines.setdefault(key, {"words": [], "left": [], "top": [], "bottom": []})
            entry["words"].append(text)
            entry["left"].append(data["left"][idx])
            entry["top"].append(data["top"][idx])
            entry["bottom"].append(data["top"][idx] + data["height"][idx])

        line_items = []
        for entry in lines.values():
            text = clean_ocr_line(" ".join(entry["words"]))
            if not text:
                continue
            line_items.append(
                {
                    "text": text,
                    "left": min(entry["left"]),
                    "top": min(entry["top"]),
                    "bottom": max(entry["bottom"]),
                }
            )

        for line in line_items:
            lowered = line["text"].lower()
            if not any(word in lowered for word in stock_words):
                continue
            stock_label_count += 1

            candidates = [
                item["text"]
                for item in line_items
                if item["top"] < line["top"]
                and line["top"] - item["bottom"] <= 180
                and abs(item["left"] - line["left"]) <= 260
                and is_product_name_line(item["text"])
            ]
            if candidates:
                product_name = candidates[-1]
                if product_name not in found:
                    found.append(product_name)

    return found, "OCR checked", stock_label_count


def capture_full_product_page(
    pincode: str,
    run_dir: Path,
    product_label: str = "",
) -> tuple[str, str, int, int, int, list[str], str, int]:
    pincode_dir = run_dir / pincode
    if product_label:
        pincode_dir = pincode_dir / "products" / product_label
    pincode_dir.mkdir(parents=True, exist_ok=True)

    pyautogui.press("home")
    time.sleep(1.0)

    frames: list[Image.Image] = []
    statuses: list[str] = []
    total_add_buttons = 0
    total_gray = 0

    for step in range(cfg.SCROLL["max_steps"]):
        frame = screenshot_content()
        frame_path = pincode_dir / f"part_{step + 1:02d}.png"
        frame.save(frame_path)
        frames.append(frame)

        status, add_like_count, gray_pixels = classify_frame_status(frame)
        statuses.append(status)
        total_add_buttons += add_like_count
        total_gray += gray_pixels

        if status == "Available" and len(frames) >= 2:
            break

        moved, _ = scroll_down_until_moved(frame)
        if not moved:
            break

    stitched = stitch_frames(frames)
    stitched_path = pincode_dir / f"{pincode}_full.png"
    stitched.save(stitched_path)
    out_of_stock_products, stock_note, sold_out_count = extract_out_of_stock_products(frames)

    if "Available" in statuses:
        final_status = "Available"
    elif sold_out_count > 0:
        final_status = "Out of stock / unavailable"
    else:
        final_status = "No product or service message visible"

    return (
        str(stitched_path),
        final_status,
        len(frames),
        total_add_buttons,
        total_gray,
        out_of_stock_products,
        stock_note,
        sold_out_count,
    )


def save_stage(run_dir: Path, pincode: str, stage: str) -> None:
    stage_dir = run_dir / pincode / "location_debug"
    stage_dir.mkdir(parents=True, exist_ok=True)
    pyautogui.screenshot().save(stage_dir / f"{stage}.png")


def save_report(results: list[dict], run_dir: Path) -> None:
    df = pd.DataFrame(results)
    df.to_csv(run_dir / cfg.REPORT_CSV, index=False)
    df.to_excel(run_dir / cfg.REPORT_XLSX, index=False)

    for report_path, writer in (
        (Path(cfg.REPORT_CSV), df.to_csv),
        (Path(cfg.REPORT_XLSX), df.to_excel),
    ):
        try:
            writer(report_path, index=False)
        except PermissionError:
            print(f"  [report] Could not update {report_path}; close it if it is open in Excel.")
            print(f"  [report] Current report is still saved in {run_dir / report_path.name}")


def notify_completion(run_dir: Path, processed_count: int, stop_reason: str = "") -> None:
    finished_line = "Swiggy screen bot stopped early." if stop_reason else "Swiggy screen bot finished successfully."
    marker_path = run_dir / "BOT_FINISHED.txt"
    marker_path.write_text(
        "\n".join(
            [
                finished_line,
                f"Pincodes processed: {processed_count}",
                f"Stop reason: {stop_reason}" if stop_reason else "Stop reason: none",
                f"Excel report: {Path(cfg.REPORT_XLSX).resolve()}",
                f"CSV report: {Path(cfg.REPORT_CSV).resolve()}",
                f"Run folder: {run_dir.resolve()}",
                f"Finished at: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
            ]
        ),
        encoding="utf-8",
    )

    if cfg.RETURN_TO_START_ON_COMPLETE:
        try:
            navigate(cfg.START_URL)
        except Exception as exc:
            print(f"  [done] Could not return Chrome to start page: {exc}")

    try:
        winsound.MessageBeep(winsound.MB_ICONASTERISK)
        winsound.Beep(880, 250)
        winsound.Beep(1175, 250)
    except Exception:
        pass

    if cfg.SHOW_COMPLETION_ALERT:
        try:
            alert_title = "Swiggy Bot Stopped" if stop_reason else "Swiggy Bot Complete"
            alert_status = "Swiggy bot stopped early." if stop_reason else "Swiggy bot finished."
            pyautogui.alert(
                text=(
                    f"{alert_status}\n\n"
                    f"Pincodes processed: {processed_count}\n"
                    f"{'Reason: ' + stop_reason + chr(10) if stop_reason else ''}"
                    f"Excel report saved:\n{Path(cfg.REPORT_XLSX).resolve()}"
                ),
                title=alert_title,
                button="OK",
            )
        except Exception:
            pass


def change_location(pincode: str, run_dir: Path) -> None:
    time.sleep(cfg.WAIT["before_location_click"])
    wait_for_screen_settle(max_wait=3.0)
    save_stage(run_dir, pincode, "00_before_location")

    screen = pyautogui.screenshot()
    modal_action = cfg.TEMPLATE_ACTIONS["initial_location_input"]
    modal_already_open = find_template_in_image(
        screen,
        modal_action["template"],
        modal_action["threshold"],
        modal_action.get("region"),
    )
    if modal_already_open:
        print("  [state] location modal already open")
    else:
        # Click the lower address/caret row, not the colored delivery-time text.
        # On refresh Swiggy sometimes renders a colored top label that is not the
        # actual location control.
        click_point("location_header", "location_header_address")
        time.sleep(cfg.WAIT["location_modal"])
        if not is_location_modal_visible():
            click_point("location_header_caret", "location_header_caret")
            time.sleep(cfg.WAIT["location_modal"])
    save_stage(run_dir, pincode, "01_location_modal")

    # In the video this first click opens Swiggy's full address-search screen.
    click_template_or_point("initial_location_input")
    time.sleep(cfg.WAIT["location_search_page"])
    save_stage(run_dir, pincode, "02_address_search_page")

    # The full-page input is at the top-left of the Swiggy content area.
    click_point("location_search_input", "location_search_input")
    time.sleep(0.3)
    clear_and_paste(pincode)
    save_stage(run_dir, pincode, "03_pincode_typed")
    time.sleep(cfg.WAIT["after_pincode_type"])
    save_stage(run_dir, pincode, "04_pincode_results")

    click_point("first_location_suggestion", "first_location_suggestion")
    time.sleep(cfg.WAIT["after_suggestion"])
    save_stage(run_dir, pincode, "05_map_confirm_page")

    click_point("confirm_location", "confirm_location")
    time.sleep(cfg.WAIT["after_confirm"])
    wait_for_screen_settle()
    save_stage(run_dir, pincode, "06_after_confirm")


def search_product() -> None:
    navigate(cfg.SEARCH_PAGE_URL)
    click_template_or_point("search_bar")
    time.sleep(0.3)
    pyautogui.click(*scaled_point("search_bar"))
    time.sleep(0.2)
    clear_and_paste(cfg.SEARCH_TERM)
    time.sleep(0.3)
    pyautogui.press("enter")
    time.sleep(cfg.WAIT["search_results"])
    wait_for_screen_settle()


def open_all_brand_products(pincode: str, run_dir: Path) -> tuple[str, list[dict]]:
    debug_dir = run_dir / pincode / "product_debug"
    debug_dir.mkdir(parents=True, exist_ok=True)
    pyautogui.screenshot().save(debug_dir / "00_search_results.png")

    if is_location_modal_visible():
        pyautogui.screenshot().save(debug_dir / "01_location_modal_still_open.png")
        print("  [product] Location modal is still open; skipping product click for this pincode.")
        return "Location modal still open", []

    product_checks = check_all_visible_skinq_products(pincode, run_dir, debug_dir)
    if not product_checks:
        pyautogui.screenshot().save(debug_dir / "01_no_skinq_product_visible.png")
        print("  [product] SkinQ product was not visible after scrolling; capturing current results.")
        return "SkinQ product not visible", []

    return f"Checked {len(product_checks)} SkinQ products", product_checks


def open_skinq_collection_listing() -> None:
    navigate(cfg.SKINQ_COLLECTION_URL)
    time.sleep(cfg.WAIT["collection_page"])
    wait_for_screen_settle()


def is_swiggy_error_page(screen: Image.Image) -> bool:
    arr = np.array(screen)
    hsv = cv2.cvtColor(arr, cv2.COLOR_RGB2HSV)

    # Swiggy's error page has a large magenta "Try Again" button near the
    # center-bottom of the content area.
    magenta_mask = cv2.inRange(hsv, (145, 70, 80), (175, 255, 210))
    component_count, _, stats, _ = cv2.connectedComponentsWithStats(magenta_mask)
    for idx in range(1, component_count):
        x, y, width, height, area = stats[idx]
        if (
            400 <= x <= 1100
            and 500 <= y <= 900
            and width >= 250
            and height >= 35
            and area >= 6000
        ):
            return True
    return False


def is_instamart_unavailable_page(screen: Image.Image) -> bool:
    text, _ = ocr_image_text(screen.crop((0, 80, screen.width, min(screen.height, 360))), "--psm 6")
    normalized_text = re.sub(r"\s+", " ", text.lower())
    if "do not deliver" in normalized_text or "not deliver to this location" in normalized_text:
        return True

    arr = np.array(screen)
    hsv = cv2.cvtColor(arr, cv2.COLOR_RGB2HSV)

    # The no-service Instamart page has a magenta "Go To Home" button near
    # the top of the content panel. This visual fallback works without OCR.
    magenta_mask = cv2.inRange(hsv, (145, 70, 80), (175, 255, 230))
    component_count, _, stats, _ = cv2.connectedComponentsWithStats(magenta_mask)
    for idx in range(1, component_count):
        x, y, width, height, area = stats[idx]
        if (
            250 <= x <= 850
            and 80 <= y <= 260
            and width >= 120
            and height >= 35
            and area >= 2500
        ):
            return True
    return False


def scan_skinq_listing_cards(
    pincode: str,
    run_dir: Path,
    collection_mode: bool = True,
) -> tuple[str, list[dict]]:
    debug_dir = run_dir / pincode / "listing_debug"
    debug_dir.mkdir(parents=True, exist_ok=True)
    product_dir = run_dir / pincode / "products"
    product_dir.mkdir(parents=True, exist_ok=True)

    checks: list[dict] = []
    seen_signatures: set[tuple[int, ...]] = set()
    seen_screen_signatures: set[tuple[int, ...]] = set()
    frames: list[Image.Image] = []
    no_move_count = 0

    pyautogui.press("home")
    time.sleep(0.6)

    for page_step in range(cfg.SCROLL["product_find_steps"]):
        screen = pyautogui.screenshot()
        debug_path = debug_dir / f"listing_{page_step + 1:02d}.png"
        screen.save(debug_path)
        frames.append(crop_content(screen))
        screen_signature = image_signature(crop_content(screen))

        if page_step == 0 and is_swiggy_error_page(screen):
            print("  [listing] Swiggy collection page showed Something went wrong.")
            return "SkinQ collection unavailable for pincode", []

        if screen_signature in seen_screen_signatures:
            no_move_count += 1
            print(
                f"  [listing] Repeated listing view "
                f"({no_move_count}/{cfg.SCROLL['listing_no_move_limit']})."
            )
            if no_move_count >= cfg.SCROLL["listing_no_move_limit"]:
                print("  [listing] Reached end of SkinQ listing.")
                break
        else:
            seen_screen_signatures.add(screen_signature)
            no_move_count = 0

        matches = find_listing_card_targets(screen, collection_mode=collection_mode)
        print(f"  [listing] scan {page_step + 1}: {len(matches)} SkinQ card matches")
        for x, y, confidence, template_name in matches:
            if len(checks) >= cfg.MAX_PRODUCTS_PER_PINCODE:
                print(f"  [listing] Reached max products per pincode ({cfg.MAX_PRODUCTS_PER_PINCODE}).")
                break

            card = crop_listing_card(screen, x, y)
            signature = image_signature(card)
            if signature in seen_signatures:
                continue
            seen_signatures.add(signature)

            product_number = len(checks) + 1
            product_label = f"product_{product_number:02d}"
            product_name, name_note = extract_product_name_near_match(screen, x, y)
            status, add_buttons, gray_pixels, sold_out_count, stock_note = classify_listing_card(card)
            screenshot_path = product_dir / f"{product_label}_listing_card.png"
            card.save(screenshot_path)

            print(
                f"  [listing] {product_label}: {status} via {template_name} "
                f"at {x},{y} ({confidence:.2f})"
            )
            checks.append(
                {
                    "product": product_label,
                    "product_name": product_name or product_label,
                    "product_name_detection": name_note,
                    "status": status,
                    "screenshot": str(screenshot_path),
                    "frames": 1,
                    "add_buttons": add_buttons,
                    "gray_pixels": gray_pixels,
                    "out_of_stock_products": product_name if status == "Out of stock / unavailable" else "",
                    "stock_note": stock_note,
                    "sold_out_count": sold_out_count,
                }
            )

        if len(checks) >= cfg.MAX_PRODUCTS_PER_PINCODE:
            break

        moved, _ = scroll_listing_down()
        if not moved:
            no_move_count += 1
            print(
                f"  [listing] No listing movement detected "
                f"({no_move_count}/{cfg.SCROLL['listing_no_move_limit']})."
            )
            if no_move_count >= cfg.SCROLL["listing_no_move_limit"]:
                print("  [listing] Reached end of SkinQ listing.")
                break
        else:
            no_move_count = 0

    if frames:
        stitched = stitch_frames(frames)
        stitched_path = run_dir / pincode / f"{pincode}_listing_full.png"
        stitched.save(stitched_path)

    if not checks:
        return "SkinQ product not visible", []
    return f"Scanned {len(checks)} SkinQ listing cards", checks


def is_location_modal_visible() -> bool:
    screen = pyautogui.screenshot()
    action = cfg.TEMPLATE_ACTIONS["initial_location_input"]
    return (
        find_template_in_image(
            screen,
            action["template"],
            action["threshold"],
            action.get("region"),
        )
        is not None
    )


def find_visible_skinq_matches(screen: Image.Image) -> list[tuple[int, int, float, str]]:
    matches: list[tuple[int, int, float, str]] = []
    for template in cfg.SKINQ_TEXT_TEMPLATES:
        for x, y, confidence in find_template_matches_in_image(
            screen,
            template["template"],
            template["threshold"],
            template.get("region"),
        ):
            matches.append((x, y, confidence, template["template"]))

    brand_matches = [match for match in matches if match[3] == "skinq_brand_word.png"]
    ranked_matches = brand_matches or matches
    ranked_matches.sort(key=lambda item: (item[1], item[0], -item[2]))

    deduped: list[tuple[int, int, float, str]] = []
    for x, y, confidence, template_name in ranked_matches:
        if any(abs(x - kept_x) <= 160 and abs(y - kept_y) <= 70 for kept_x, kept_y, _, _ in deduped):
            continue
        deduped.append((x, y, confidence, template_name))
    return deduped


def click_visible_skinq_product(debug_dir: Path) -> bool:
    for step in range(cfg.SCROLL["product_find_steps"]):
        screen = pyautogui.screenshot()
        screen.save(debug_dir / f"find_skinq_{step + 1:02d}.png")

        matches = find_visible_skinq_matches(screen)
        if matches:
            x, y, confidence, template_name = matches[0]
            print(f"  [product] clicking SkinQ product text via {template_name} ({confidence:.2f})")
            pyautogui.click(x, y)
            return True

        before_scroll = screenshot_content()
        moved, _ = scroll_down_until_moved(before_scroll)
        if not moved:
            print("  [product] Could not move search results any further.")
            break

    return False


def check_all_visible_skinq_products(pincode: str, run_dir: Path, debug_dir: Path) -> list[dict]:
    checks: list[dict] = []
    seen_signatures: set[tuple[int, ...]] = set()

    for page_step in range(cfg.SCROLL["product_find_steps"]):
        screen = pyautogui.screenshot()
        screen.save(debug_dir / f"scan_skinq_{page_step + 1:02d}.png")
        matches = find_visible_skinq_matches(screen)

        new_matches = []
        for x, y, confidence, template_name in matches:
            signature = product_match_signature(screen, x, y)
            if signature in seen_signatures:
                continue
            seen_signatures.add(signature)
            new_matches.append((x, y, confidence, template_name))

        for x, y, confidence, template_name in new_matches:
            if len(checks) >= cfg.MAX_PRODUCTS_PER_PINCODE:
                print(f"  [product] Reached max products per pincode ({cfg.MAX_PRODUCTS_PER_PINCODE}).")
                return checks

            product_number = len(checks) + 1
            product_label = f"product_{product_number:02d}"
            product_name, name_note = extract_product_name_near_match(screen, x, y)
            print(
                f"  [product] checking {product_label} via {template_name} "
                f"at {x},{y} ({confidence:.2f})"
            )
            pyautogui.click(x, y)
            time.sleep(cfg.WAIT["product_page"])
            wait_for_screen_settle()
            if not product_name:
                page_screen = pyautogui.screenshot()
                product_name, page_name_note = extract_product_name_from_page_header(page_screen)
                name_note = page_name_note
            (
                screenshot_path,
                status,
                frames,
                add_buttons,
                gray_pixels,
                out_of_stock_products,
                stock_note,
                sold_out_count,
            ) = capture_full_product_page(pincode, run_dir, product_label)
            if status == "No product or service message visible":
                status = "Out of stock / unavailable"
                stock_note = f"{stock_note}; no ADD button found after full scroll"
            checks.append(
                {
                    "product": product_label,
                    "product_name": product_name or product_label,
                    "product_name_detection": name_note,
                    "status": status,
                    "screenshot": screenshot_path,
                    "frames": frames,
                    "add_buttons": add_buttons,
                    "gray_pixels": gray_pixels,
                    "out_of_stock_products": "; ".join(out_of_stock_products),
                    "stock_note": stock_note,
                    "sold_out_count": sold_out_count,
                }
            )
            pyautogui.hotkey("alt", "left")
            time.sleep(cfg.WAIT["product_page"])
            wait_for_screen_settle(max_wait=2.0)

        before_scroll = screenshot_content()
        moved, _ = scroll_down_until_moved(before_scroll)
        if not moved:
            print("  [product] Reached the end of searchable SkinQ results.")
            break

    return checks


def self_test(video_frames_dir: str) -> None:
    frames_dir = Path(video_frames_dir)
    if not frames_dir.exists():
        raise FileNotFoundError(f"Video frames folder not found: {frames_dir}")

    print("SELF TEST")
    for action_name, action in cfg.TEMPLATE_ACTIONS.items():
        best: tuple[float, str] = (0.0, "")
        for frame_path in sorted(frames_dir.glob("frame_*.png")):
            frame = Image.open(frame_path).convert("RGB")
            match = find_template_in_image(frame, action["template"], 0.0)
            if match and match[2] > best[0]:
                best = (match[2], frame_path.name)
        result = "PASS" if best[0] >= action["threshold"] else "LOW"
        print(
            f"  {result} {action_name}: {best[0]:.2f} on {best[1] or 'none'} "
            f"(threshold {action['threshold']})"
        )

    result_frames = []
    for frame_path in sorted(frames_dir.glob("frame_*.png")):
        frame = crop_content(Image.open(frame_path).convert("RGB"))
        status, add_buttons, gray = classify_frame_status(frame)
        if "Available" in status or "stock" in status:
            result_frames.append(frame)
        print(f"  status {frame_path.name}: {status} add_like={add_buttons} gray={gray}")

    if result_frames:
        out_dir = cfg.SCREENSHOT_FOLDER / "self_test"
        out_dir.mkdir(parents=True, exist_ok=True)
        stitched = stitch_frames(result_frames[:3])
        out_path = out_dir / "stitched_sample.png"
        stitched.save(out_path)
        print(f"  stitched sample: {out_path.resolve()}")


def screen_check(focus: bool = True) -> None:
    if focus:
        focus_chrome()
    screen = pyautogui.screenshot()
    out_dir = cfg.SCREENSHOT_FOLDER / "screen_check"
    out_dir.mkdir(parents=True, exist_ok=True)
    current_path = out_dir / "current_screen.png"
    screen.save(current_path)

    print("LIVE SCREEN CHECK")
    print(f"  screen size: {screen.size[0]}x{screen.size[1]}")
    print(f"  screenshot: {current_path.resolve()}")
    for action_name, action in cfg.TEMPLATE_ACTIONS.items():
        match = find_template_in_image(screen, action["template"], 0.0)
        if match:
            x, y, confidence = match
            result = "PASS" if confidence >= action["threshold"] else "LOW"
            print(
                f"  {result} {action_name}: {confidence:.2f} at {x},{y} "
                f"(threshold {action['threshold']})"
            )
        else:
            print(f"  MISS {action_name}: template not readable")


def run(limit: int | None, dry_run: bool, focus: bool) -> None:
    pincodes = load_pincodes(limit)
    if not pincodes:
        raise RuntimeError("No pincodes found")

    run_dir = cfg.SCREENSHOT_FOLDER / datetime.now().strftime("screen_run_%Y%m%d_%H%M%S")
    run_dir.mkdir(parents=True, exist_ok=True)

    print("VISIBLE CHROME SCREEN BOT")
    print(f"Pincodes: {len(pincodes)}")
    print(f"Search term: {cfg.SEARCH_TERM}")
    print(f"Output: {run_dir.resolve()}")
    print()
    if dry_run:
        print("Dry run enabled. No clicks will be performed.")
        print("Pincodes to process:")
        for pincode in pincodes:
            print(f"  {pincode}")
        return

    print("Before continuing:")
    print("  1. Open Chrome on the main monitor.")
    print("  2. Login to Swiggy if needed.")
    print("  3. Keep Chrome maximized and do not move the mouse while the bot runs.")
    print("  4. Move the mouse to the top-left corner to emergency stop.")
    input("Press ENTER when Chrome is ready...")
    if focus and not focus_chrome():
        return

    results: list[dict] = []
    stop_reason = ""
    for index, pincode in enumerate(pincodes, start=1):
        print("-" * 60)
        print(f"[{index}/{len(pincodes)}] {pincode}")

        status = "Failed"
        screenshot_path = ""
        frames = 0
        add_buttons = 0
        gray_pixels = 0
        out_of_stock_products: list[str] = []
        stock_detection_note = ""
        sold_out_count = 0
        product_checks: list[dict] = []
        product_status = ""
        error = ""
        stop_after_current = False

        try:
            navigate(cfg.START_URL)
            change_location(pincode, run_dir)
            current_screen = pyautogui.screenshot()
            if is_instamart_unavailable_page(current_screen):
                fail_path = run_dir / pincode / f"{pincode}_instamart_unavailable.png"
                fail_path.parent.mkdir(parents=True, exist_ok=True)
                current_screen.save(fail_path)
                screenshot_path = str(fail_path)
                product_status = "Instamart not deliverable at this pincode"
                status = product_status
                error = "Stopped: Swiggy Instamart does not deliver to this location yet."
                stop_reason = f"Instamart not deliverable for pincode {pincode}"
                stop_after_current = True
                print(f"  [stop] {error}")
            else:
                open_skinq_collection_listing()
                current_screen = pyautogui.screenshot()
                if is_instamart_unavailable_page(current_screen):
                    fail_path = run_dir / pincode / f"{pincode}_instamart_unavailable.png"
                    fail_path.parent.mkdir(parents=True, exist_ok=True)
                    current_screen.save(fail_path)
                    screenshot_path = str(fail_path)
                    product_status = "Instamart not deliverable at this pincode"
                    status = product_status
                    error = "Stopped: Swiggy Instamart does not deliver to this location yet."
                    stop_reason = f"Instamart not deliverable for pincode {pincode}"
                    stop_after_current = True
                    print(f"  [stop] {error}")
                else:
                    product_status, product_checks = scan_skinq_listing_cards(
                        pincode,
                        run_dir,
                        collection_mode=True,
                    )
            if not stop_after_current and product_status == "SkinQ collection unavailable for pincode":
                print("  [listing] Falling back to normal SkinQ search for this pincode.")
                search_product()
                product_status, product_checks = scan_skinq_listing_cards(
                    pincode,
                    run_dir,
                    collection_mode=False,
                )
            if product_checks:
                screenshot_path = product_checks[0]["screenshot"]
                frames = sum(int(check["frames"]) for check in product_checks)
                add_buttons = sum(int(check["add_buttons"]) for check in product_checks)
                gray_pixels = sum(int(check["gray_pixels"]) for check in product_checks)
                sold_out_count = sum(int(check["sold_out_count"]) for check in product_checks)
                out_of_stock_products = [
                    check["product_name"]
                    for check in product_checks
                    if check["status"] == "Out of stock / unavailable"
                ]
                stock_detection_note = " | ".join(
                    f"{check['product']}: {check['stock_note']}" for check in product_checks
                )
                if any(check["status"] == "Available" for check in product_checks):
                    status = "Available"
                elif all(check["status"] == "Out of stock / unavailable" for check in product_checks):
                    status = "Out of stock / unavailable"
                else:
                    status = "Mixed / review product details"
            if product_status == "SkinQ product not visible":
                status = "SkinQ product not visible"
            elif product_status == "Location modal still open":
                status = "Location modal still open"
            elif product_status == "SkinQ collection unavailable for pincode":
                status = "SkinQ collection unavailable for pincode"
            elif product_status == "Instamart not deliverable at this pincode":
                status = product_status
            print(f"  Status: {status}")
            print(f"  Screenshot: {screenshot_path}")
        except pyautogui.FailSafeException:
            raise
        except Exception as exc:
            error = str(exc)
            print(f"  Error: {error}")
            try:
                fail_path = run_dir / pincode / f"{pincode}_error.png"
                fail_path.parent.mkdir(parents=True, exist_ok=True)
                pyautogui.screenshot().save(fail_path)
                screenshot_path = str(fail_path)
            except Exception:
                pass

        results.append(
            {
                "pincode": pincode,
                "search_term": cfg.SEARCH_TERM,
                "status": status,
                "screenshot": screenshot_path,
                "product_step": product_status,
                "products_checked": len(product_checks),
                "product_statuses": " | ".join(
                    f"{check['product_name']}={check['status']}" for check in product_checks
                ),
                "product_name_detection": " | ".join(
                    f"{check['product']}={check['product_name_detection']}" for check in product_checks
                ),
                "product_screenshots": " | ".join(
                    check["screenshot"] for check in product_checks
                ),
                "out_of_stock_products": "; ".join(out_of_stock_products),
                "out_of_stock_count": len(out_of_stock_products),
                "sold_out_label_count": sold_out_count,
                "out_of_stock_detection": stock_detection_note,
                "frames_captured": frames,
                "add_button_like_regions": add_buttons,
                "gray_card_pixels": gray_pixels,
                "error": error,
                "checked_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            }
        )

        save_report(results, run_dir)
        if stop_after_current:
            break

    print("=" * 60)
    if stop_reason:
        print(f"Stopped early: {stop_reason}")
    print(f"Done. Excel report: {Path(cfg.REPORT_XLSX).resolve()}")
    print(f"CSV report: {Path(cfg.REPORT_CSV).resolve()}")
    print(f"Run folder: {run_dir.resolve()}")
    notify_completion(run_dir, len(results), stop_reason)


def main() -> None:
    parser = argparse.ArgumentParser(description="Visible Chrome Swiggy screenshot bot.")
    parser.add_argument("--limit", type=int, default=cfg.PINCODE_LIMIT)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--self-test", action="store_true")
    parser.add_argument("--screen-check", action="store_true")
    parser.add_argument("--no-focus", action="store_true")
    parser.add_argument("--video-frames", default="video_frames")
    args = parser.parse_args()
    if args.self_test:
        self_test(args.video_frames)
        return
    if args.screen_check:
        screen_check(focus=not args.no_focus)
        return
    run(args.limit, args.dry_run, focus=not args.no_focus)


if __name__ == "__main__":
    main()
