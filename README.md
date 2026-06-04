# Swiggy Instamart Screen Bot

Visible Chrome bot for checking SkinQ product availability on Swiggy Instamart by pincode.

## What It Does

- Opens Swiggy Instamart in your visible Chrome window.
- Changes location for each pincode in `pincodes.csv`.
- Opens the SkinQ collection listing.
- Checks SkinQ product cards directly from the listing page.
- Detects available products from the blue `+` button.
- Detects out-of-stock products from the visible `SOLD OUT` label.
- Saves screenshots and a CSV/XLSX report.

## Files To Keep

- `screen_bot.py` - main bot
- `screen_config.py` - pincode/search/screen settings
- `pincodes.csv` - input pincodes
- `templates/` - image templates used by the bot
- `requirements.txt` - Python dependencies
- `run_screen_bot.bat` - launcher
- `bot_venv/` - local Python environment

## Run

1. Open Chrome normally and log in to Swiggy.
2. Maximize Chrome on the main monitor.
3. Double-click `run_screen_bot.bat`.
4. Press ENTER in the terminal when Chrome is ready.
5. Do not move the mouse while it runs.
6. Move the mouse to the top-left corner to emergency stop.

## Output

The bot creates these files when it runs:

- `screenshots/screen_run_*/...`
- `swiggy_screen_report.csv`
- `swiggy_screen_report.xlsx`

These are generated files and can be deleted safely between runs.

## OCR Setup

Install Tesseract OCR if you want product names and `Sold out` labels to be read from screenshots.

Download for Windows:

- https://github.com/UB-Mannheim/tesseract/wiki

Official Tesseract installation docs:

- https://tesseract-ocr.github.io/tessdoc/Installation.html

Recommended install path:

```text
C:\Program Files\Tesseract-OCR\tesseract.exe
```

The bot auto-detects that path. If you install somewhere else, set `TESSERACT_CMD` to the full path of `tesseract.exe`.
# swiggy-screenshot-bot
# swiggy-screenshot-bot
