import csv
import io
import time
import random
import requests
from pathlib import Path
from PIL import Image

# ------------------ CONFIG ------------------
X_API_KEY = "YOUR_X_API_KEY"             # From Adobe Developer Console (same project for Stock and CC Libraries)
BEARER    = "YOUR_BEARER_TOKEN"          # OAuth 2.0 token for your Adobe ID
PRODUCT_HEADER = "good-tier-vehicles/1.0"

CSV_IN   = "qb_fitment_parsed.csv"       # sku,start_year,end_year,make,model (from earlier step)
LIB_NAME = "Good tier vehicles"
MAX_ASSETS_PER_MAKE = 8                  # limit to keep library tidy
RESULTS_PER_QUERY   = 25

# ------------- COMMON HEADERS --------------
STOCK_HEADERS = {
    "x-api-key": X_API_KEY,
    "Authorization": f"Bearer {BEARER}",
    "x-product": PRODUCT_HEADER
}
LIB_HEADERS = {
    "x-api-key": X_API_KEY,
    "Authorization": f"Bearer {BEARER}",
    "x-product": PRODUCT_HEADER,
    "Content-Type": "application/json"
}

# ---------------- STOCK API ----------------
def stock_search(query, limit=RESULTS_PER_QUERY):
    url = "https://stock.adobe.io/Rest/Media/1/Search/Files"
    params = {
        "locale": "en_US",
        "search_parameters[words]": query,
        "result_columns[]": ["id","title","thumbnail_url","thumbnail_url_1000"],
        "limit": limit,
        "filters[content_type:photo]": 1,
    }
    r = requests.get(url, headers=STOCK_HEADERS, params=params, timeout=30)
    r.raise_for_status()
    return r.json().get("files", [])

def download_preview_url(file_obj):
    return file_obj.get("thumbnail_url_1000") or file_obj.get("thumbnail_url")

def fetch_bytes(url):
    r = requests.get(url, timeout=30)
    r.raise_for_status()
    return r.content

# --------- CREATIVE CLOUD LIBRARIES --------
def list_libraries():
    url = "https://cc-libraries.adobe.io/api/v1/libraries"
    r = requests.get(url, headers=LIB_HEADERS, timeout=30)
    r.raise_for_status()
    return r.json().get("libraries", [])

def ensure_library(name):
    libs = list_libraries()
    for lib in libs:
        if lib.get("name") == name:
            return lib.get("id")
    # create library
    url = "https://cc-libraries.adobe.io/api/v1/libraries"
    payload = {"name": name}
    r = requests.post(url, headers=LIB_HEADERS, json=payload, timeout=30)
    r.raise_for_status()
    return r.json()["id"]

def upload_raster_to_library(lib_id, filename, data_bytes, title=None, keywords=None):
    """
    Uploads a raster asset (JPG/PNG) to a CC Library.
    """
    # 1) Create element (metadata)
    url_create = f"https://cc-libraries.adobe.io/api/v1/libraries/{lib_id}/elements"
    meta = {
        "name": title or filename,
        "type": "image",                # raster image element
        "keywords": keywords or []
    }
    r = requests.post(url_create, headers=LIB_HEADERS, json=meta, timeout=30)
    r.raise_for_status()
    elem = r.json()
    elem_id = elem["id"]

    # 2) Upload binary content to the element’s content endpoint
    url_content = f"https://cc-libraries.adobe.io/api/v1/libraries/{lib_id}/elements/{elem_id}/content"
    headers = dict(LIB_HEADERS)
    headers["Content-Type"] = "image/jpeg" if filename.lower().endswith(".jpg") else "image/png"
    r2 = requests.put(url_content, headers=headers, data=data_bytes, timeout=60)
    r2.raise_for_status()
    return elem_id

# -------------- CONTACT SHEET --------------
def make_contact_sheet(image_bytes_list, cols=4, cell=320, pad=10):
    imgs = []
    for b in image_bytes_list:
        im = Image.open(io.BytesIO(b)).convert("RGB")
        im.thumbnail((cell, cell))
        imgs.append(im)
    rows = (len(imgs) + cols - 1) // cols
    W = cols * cell + (cols + 1) * pad
    H = rows * cell + (rows + 1) * pad
    sheet = Image.new("RGB", (W, H), "white")
    x = y = pad
    for i, im in enumerate(imgs):
        sheet.paste(im, (x, y))
        x += cell + pad
        if (i + 1) % cols == 0:
            x = pad
            y += cell + pad
    out = io.BytesIO()
    sheet.save(out, format="JPEG", quality=88)
    return out.getvalue()

# ------------------ MAIN -------------------
def main():
    lib_id = ensure_library(LIB_NAME)
    print(f"Using Library: {LIB_NAME} ({lib_id})")

    # read CSV and build simple queries per make/model
    seen_per_make = {}
    rows = []
    with open(CSV_IN, newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for r in reader:
            make  = (r.get("make") or "").strip()
            model = (r.get("model") or "").strip()
            start = r.get("start_year")
            end   = r.get("end_year")
            if not make:
                continue
            key = make.lower()
            seen_per_make.setdefault(key, 0)
            if seen_per_make[key] >= MAX_ASSETS_PER_MAKE:
                continue
            # build query (tune to taste)
            q = f"{make} {model} car front 3/4 exterior"
            files = stock_search(q, limit=RESULTS_PER_QUERY)
            if not files:
                continue
            # pick first good-looking preview
            urls = [download_preview_url(fi) for fi in files]
            urls = [u for u in urls if u]
            if not urls:
                continue
            preview = fetch_bytes(urls[0])
            title = f"{make} {model or ''} FPO".strip()
            keywords = [make, model] if model else [make]
            upload_raster_to_library(lib_id, f"{make}_{model or 'vehicle'}.jpg", preview, title=title, keywords=keywords)
            seen_per_make[key] += 1

            # polite pacing
            time.sleep(random.uniform(0.8, 1.7))

    # OPTIONAL: create a contact sheet and upload it too
    # (You could re-use the bytes you downloaded above; for brevity we just skip rebuild here.)
    print("Done uploading FPOs to the Library.")

if __name__ == "__main__":
    main()
