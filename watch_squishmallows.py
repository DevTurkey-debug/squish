import os
import json
import smtplib
from email.mime.text import MIMEText
from pathlib import Path
import requests
from datetime import datetime

KROGER_BASE_URL = "https://api.kroger.com/v1"
TOKEN_URL = f"{KROGER_BASE_URL}/connect/oauth2/token"

CLIENT_ID = os.getenv("KROGER_CLIENT_ID")
CLIENT_SECRET = os.getenv("KROGER_CLIENT_SECRET")
LOCATION_ID = os.getenv("KROGER_LOCATION_ID")

ALERT_TO = os.getenv("ALERT_TO")       # where alerts are sent
ALERT_FROM = os.getenv("ALERT_FROM")   # smtp login / from address
SMTP_SERVER = os.getenv("SMTP_SERVER", "smtp.gmail.com")
SMTP_PORT = int(os.getenv("SMTP_PORT", "465"))
SMTP_USER = os.getenv("SMTP_USER")
SMTP_PASS = os.getenv("SMTP_PASS")

DATA_FILE = Path("last_prices.json")
PRICE_THRESHOLD = float(os.getenv("PRICE_THRESHOLD", "9999"))  # optional max price you care about


def get_access_token():
    """Use client_credentials flow to get an access token."""
    resp = requests.post(
        TOKEN_URL,
        data={"grant_type": "client_credentials", "scope": "product.compact"},
        auth=(CLIENT_ID, CLIENT_SECRET),
    )
    resp.raise_for_status()
    return resp.json()["access_token"]


def fetch_squishmallows(token):
    """Search for Squishmallows at your Fry's location."""
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}
    # Basic search – adjust term/limit as needed
    params = {
        "filter.term": "squishmallows",
        "filter.locationId": LOCATION_ID,
        "filter.limit": 50,
    }
    resp = requests.get(f"{KROGER_BASE_URL}/products", headers=headers, params=params)
    resp.raise_for_status()
    data = resp.json()

    products = []

    for item in data.get("data", []):
        product_id = item.get("productId") or item.get("productId".lower(), "")
        description = item.get("description", {}).get("value", "")
        brand = item.get("brand", "")
        size = None
        price = None

        # Items array usually holds price & size info
        if item.get("items"):
            first = item["items"][0]
            size = first.get("size")

            # Favor promotional price if present
            price_info = first.get("price", {})
            promo = price_info.get("promo")
            regular = price_info.get("regular")
            price = promo if promo is not None else regular

        if price is None:
            continue

        # crude "small" filter – keep anything 8" or smaller or with 'Micromallows'
        text = f"{description} {size}".lower()
        is_small = (
            "micromallows" in text
            or '5"' in text
            or '5 in' in text
            or '8"' in text
            or '8 in' in text
        )

        if not is_small:
            continue

        if price > PRICE_THRESHOLD:
            continue

        products.append(
            {
                "id": product_id,
                "name": description,
                "brand": brand,
                "size": size,
                "price": price,
            }
        )

    return products


def load_last_prices():
    if DATA_FILE.exists():
        try:
            return json.loads(DATA_FILE.read_text())
        except Exception:
            return {}
    return {}


def save_last_prices(price_map):
    DATA_FILE.write_text(json.dumps(price_map, indent=2))


def detect_deals(current_products, last_prices):
    """Return list of products that are new or cheaper than before."""
    deals = []
    new_price_map = {}

    for p in current_products:
        pid = p["id"]
        current_price = p["price"]
        prev = last_prices.get(pid)

        new_price_map[pid] = {
            "name": p["name"],
            "price": current_price,
        }

        if prev is None:
            reason = "New item"
        elif current_price < prev.get("price", 9999):
            reason = f"Price drop from ${prev['price']:.2f} to ${current_price:.2f}"
        else:
            continue

        deals.append(
            {
                "id": pid,
                "name": p["name"],
                "size": p["size"],
                "price": current_price,
                "reason": reason,
            }
        )

    return deals, new_price_map


def send_email(deals):
    if not deals:
        return

    lines = []
    lines.append(f"Found {len(deals)} Squishmallow deal(s) at Fry's:\n")
    for d in deals:
        lines.append(
            f"- {d['name']} ({d['size']}) — ${d['price']:.2f}  [{d['reason']}]"
        )

    body = "\n".join(lines)
    msg = MIMEText(body)
    msg["Subject"] = f"[Fry's] Squishmallow Deals ({datetime.now().strftime('%Y-%m-%d %H:%M')})"
    msg["From"] = ALERT_FROM
    msg["To"] = ALERT_TO

    with smtplib.SMTP_SSL(SMTP_SERVER, SMTP_PORT) as server:
        server.login(SMTP_USER, SMTP_PASS)
        server.send_message(msg)


def main():
    if not all([CLIENT_ID, CLIENT_SECRET, LOCATION_ID, ALERT_TO, ALERT_FROM, SMTP_USER, SMTP_PASS]):
        raise SystemExit("Missing one or more required environment variables.")

    token = get_access_token()
    current_products = fetch_squishmallows(token)
    last_prices = load_last_prices()
    deals, new_price_map = detect_deals(current_products, last_prices)

    if deals:
        send_email(deals)

    save_last_prices(new_price_map)


if __name__ == "__main__":
    main()
