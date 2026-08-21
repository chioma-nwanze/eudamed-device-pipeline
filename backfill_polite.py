import time
import requests

BASE_URL = "https://ec.europa.eu/tools/eudamed/api/"  # adjust to your endpoint
REQUEST_DELAY = 0.001     # seconds to pause before every request
MAX_RETRIES = 5         # retry attempts on 429 / 5xx before giving up
BACKOFF_BASE = 2.0      # wait = BACKOFF_BASE ** attempt (1s, 2s, 4s, 8s, 16s)

session = requests.Session()
# The EUDAMED gateway returns HTTP 502 for the default "python-requests/x.y.z"
# User-Agent, so identify the crawler with a descriptive UA (incl. contact info).
session.headers.update({
    "User-Agent": "eudamed-crawler/1.0 (research; saleh.mohamed@newcastle.ac.uk)",
    "Accept": "application/json",
})


def polite_get(path, params):
    """GET a URL politely: pause between requests, retry on 429/5xx. """
    time.sleep(REQUEST_DELAY)
    for attempt in range(MAX_RETRIES + 1):
        response = session.get(BASE_URL + path, params=params, timeout=30)
        retryable = response.status_code == 429 or response.status_code >= 500
        if not retryable:
            response.raise_for_status()
            return response.json()
        if attempt == MAX_RETRIES:
            response.raise_for_status()
        retry_after = response.headers.get("Retry-After")
        if retry_after is not None and retry_after.isdigit():
            wait = int(retry_after)
        else:
            wait = BACKOFF_BASE ** attempt  # 1, 2, 4, 8, 16 seconds

        print(
            f"Got HTTP {response.status_code}; waiting {wait:.0f}s "
            f"(retry {attempt + 1}/{MAX_RETRIES})"
        )
        time.sleep(wait)


def fetch_one_page(page_number, page_size):
    """Fetch one page of device records from EUDAMED via polite_get."""
    return polite_get(
        "devices/udiDiData",
        params={
            "page": page_number,      # 0-indexed (Spring pagination)
            "size": page_size,        # NB: "pageSize" is ignored; the param is "size"
            "iso2Code": "en",
            "languageIso2Code": "en"
            },
    )

if __name__ == "__main__":
    page_number = 0          # first page (0-indexed)
    page_size = 100
    response = fetch_one_page(page_number, page_size)
    records = response["content"] 
    print(
        f"Fetched {len(records)} records from page {page_number} "
        f"({response['totalElements']} total across {response['totalPages']} pages)."
    )
