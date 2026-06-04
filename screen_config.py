from pathlib import Path

INPUT_FILE = "pincodes.csv"
PINCODE_COLUMN = "pincode"
PINCODE_LIMIT = None
MAX_PRODUCTS_PER_PINCODE = 20
RETURN_TO_START_ON_COMPLETE = True
SHOW_COMPLETION_ALERT = True

START_URL = "https://www.swiggy.com/instamart?entryId=1234&entryName=mainTileEntry4&v=1"
SEARCH_PAGE_URL = "https://www.swiggy.com/instamart/search?custom_back=true"
SKINQ_COLLECTION_URL = (
    "https://www.swiggy.com/instamart/collection-listing"
    "?collectionId=106463&custom_back=true&brand=SKINQ"
)
SEARCH_TERM = "SkinQ"
CHROME_TITLE_KEYWORDS = ("Google Chrome",)

SCREENSHOT_FOLDER = Path("screenshots")
REPORT_XLSX = "swiggy_screen_report.xlsx"
REPORT_CSV = "swiggy_screen_report.csv"
TEMPLATES_DIR = Path("templates")

# The bot works on the visible Chrome window. These coordinates match the
# 1920x1080 recording/current Chrome layout and are scaled for other screens.
BASE_SCREEN_SIZE = (1920, 1080)
COORDS = {
    "location_header": (805, 244),
    "location_header_caret": (850, 244),
    "initial_location_input": (840, 598),
    "location_search_input": (596, 216),
    "first_location_suggestion": (620, 344),
    "confirm_location": (960, 956),
    "search_bar": (650, 230),
    "first_product_card": (640, 510),
    "scroll_focus": (1450, 520),
    "explore_all_items": (610, 725),
}

TEMPLATE_ACTIONS = {
    "location_header": {
        "template": "location_box.png",
        "threshold": 0.40,
        "fallback": "location_header",
        "region": (570, 185, 880, 270),
    },
    "initial_location_input": {
        "template": "location_input.png",
        "threshold": 0.48,
        "fallback": "initial_location_input",
        "region": (650, 540, 1020, 650),
    },
    "location_search_input": {
        "template": "location_search_bar.png",
        "threshold": 0.55,
        "fallback": "location_search_input",
        "region": (460, 180, 820, 250),
    },
    "first_location_suggestion": {
        "template": "location_first_result.png",
        "threshold": 0.48,
        "fallback": "first_location_suggestion",
        "region": (460, 300, 900, 390),
    },
    "confirm_location": {
        "template": "confirm_location.png",
        "threshold": 0.62,
        "fallback": "confirm_location",
        "region": (460, 900, 1450, 1005),
    },
    "search_bar": {
        "template": "instamart_search_box.png",
        "threshold": 0.50,
        "fallback": "search_bar",
        "region": (460, 180, 1460, 260),
    },
}

SKINQ_TEXT_TEMPLATES = (
    {
        "template": "skinq_brand_word.png",
        "threshold": 0.90,
        "region": (360, 260, 1400, 900),
    },
    {
        "template": "skinq_text_card_left.png",
        "threshold": 0.72,
        "region": (360, 260, 1400, 900),
    },
    {
        "template": "skinq_text_card_right.png",
        "threshold": 0.72,
        "region": (360, 260, 1400, 900),
    },
    {
        "template": "skinq_text_collection_left.png",
        "threshold": 0.72,
        "region": (360, 260, 1400, 900),
    },
    {
        "template": "skinq_text_collection_right.png",
        "threshold": 0.72,
        "region": (360, 260, 1400, 900),
    },
)

# Crop only the web content while stitching. This removes browser chrome and
# the Windows taskbar from the repeated scroll screenshots.
CONTENT_CROP = {
    "left": 0,
    "top": 180,
    "right_margin": 0,
    "bottom_margin": 75,
}

WAIT = {
    "page_load": 5.0,
    "before_location_click": 2.5,
    "location_modal": 1.5,
    "location_search_page": 2.0,
    "after_pincode_type": 6.0,
    "after_suggestion": 4.0,
    "after_confirm": 7.0,
    "search_results": 3.0,
    "product_page": 2.5,
    "product_detail_scroll": 1.0,
    "collection_page": 5.0,
    "after_scroll": 0.55,
}

SCROLL = {
    "max_steps": 8,
    "product_find_steps": 30,
    "wheel_clicks": -12,
    "listing_wheel_clicks": -18,
    "listing_no_move_limit": 3,
    "listing_page_down_repeats": 3,
    "focus_jiggle_px": 2,
    "overlap_px": 110,
    "dynamic_overlap_min": 40,
    "dynamic_overlap_max": 360,
    "same_frame_threshold": 2.0,
    "listing_move_threshold": 0.55,
}

# Simple visual status heuristics. Blue plus/ADD buttons mean available.
# Out-of-stock is decided from OCR-visible "Sold out" / unavailable text.
AVAILABILITY = {
    "add_button_min_count": 1,
    "card_min_pixels": 2500,
    "sold_out_threshold": 0.72,
}
