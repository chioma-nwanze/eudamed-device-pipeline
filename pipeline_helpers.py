# PIPELINE HELPER METHODS
# This file contains the smaller methods used by the final EUDAMED pipeline

import json
import time
from pathlib import Path
import requests
from pymongo import MongoClient, UpdateOne


# SHARED SETTINGS
# Store the main EUDAMED API URL in a variable
BASE_API_URL = "https://ec.europa.eu/tools/eudamed/api/"

# The address of MongoDB on the local machine
MONGODB_URI = "mongodb://localhost:27017"

# Store the backfill progress file in the same folder as this file
PROGRESS_FILE = Path(__file__).with_name("crawl_progress.json")

# Settings used for polite API requests
HEADERS = {"User-Agent": "EUDAMED Crawler"}
REQUEST_TIMEOUT = 60
RETRY_STATUS_CODES = [429, 500, 502, 503, 504]
MAX_RETRIES = 5
BACKOFF_BASE = 1


# POLITE API REQUEST METHOD
# Send a request to EUDAMED and retry temporary API errors
def polite_get(path, params=None):
    # Build the complete endpoint URL
    url = f"{BASE_API_URL}{path.lstrip('/')}"

    # Try the request, then retry temporary errors when needed
    for attempt in range(MAX_RETRIES + 1):
        response = requests.get(
            url,
            params=params,
            headers=HEADERS,
            timeout=REQUEST_TIMEOUT
        )

        # If this is not a retryable error, handle it normally
        if response.status_code not in RETRY_STATUS_CODES:
            response.raise_for_status()
            return response

        # After the final allowed retry, stop and show the API error
        if attempt == MAX_RETRIES:
            response.raise_for_status()

        # Use the API's requested waiting time when it provides one
        retry_after = response.headers.get("Retry-After")

        if retry_after is not None:
            try:
                wait_seconds = float(retry_after)
            except ValueError:
                wait_seconds = BACKOFF_BASE ** attempt
        else:
            # Otherwise, wait longer after each failed attempt
            wait_seconds = BACKOFF_BASE ** attempt

        print(
            f"Retryable error {response.status_code}. "
            f"Retry after {wait_seconds} seconds."
        )

        time.sleep(wait_seconds)


# DATA CLEANING METHODS
# Lookup dictionary for common EUDAMED codes
CODE_LABELS = {
    # Risk class codes
    "refdata.risk-class.class-i": "Class I",
    "refdata.risk-class.class-is": "Class Is",
    "refdata.risk-class.class-im": "Class Im",
    "refdata.risk-class.class-ir": "Class Ir",
    "refdata.risk-class.class-iia": "Class IIa",
    "refdata.risk-class.class-iib": "Class IIb",
    "refdata.risk-class.class-iii": "Class III",

    # Device status codes
    "refdata.device-model-status.on-the-market": "On the market",
    "refdata.device-model-status.no-longer-placed-on-the-market": "No longer placed on the market",
    "refdata.device-model-status.withdrawn": "Withdrawn",

    # Actor status codes
    "refdata.actor-status.active": "Active",
    "refdata.actor-status.inactive": "Inactive",
}


# Convert a raw EUDAMED code into a readable label
def label_for_code(code):
    # If there is no code, return None
    if not code:
        return None

    # If the code exists in the lookup dictionary, return the readable label
    if code in CODE_LABELS:
        return CODE_LABELS[code]

    # If the code is unknown, return the original code
    # This avoids losing information
    return code


# Build cleaned fields for one device record
def build_cleaned_fields(device):
    # This dictionary will store the new cleaned fields
    cleaned_fields = {}

    # Extract the risk class code from the raw riskClass field
    risk_class = device.get("riskClass")

    if isinstance(risk_class, dict):
        risk_class_code = risk_class.get("code")

        if risk_class_code:
            cleaned_fields["riskClassCode"] = risk_class_code
            cleaned_fields["riskClassLabel"] = label_for_code(risk_class_code)

    # Extract the device status code from the raw deviceStatusType field
    device_status_type = device.get("deviceStatusType")

    if isinstance(device_status_type, dict):
        device_status_code = device_status_type.get("code")

        if device_status_code:
            cleaned_fields["deviceStatusCode"] = device_status_code
            cleaned_fields["deviceStatusLabel"] = label_for_code(device_status_code)

    # Trim the manufacturer name where available
    manufacturer_name = device.get("manufacturerName")

    if isinstance(manufacturer_name, str):
        cleaned_fields["manufacturerNameClean"] = manufacturer_name.strip()

    return cleaned_fields


# MONGODB CONNECTION
# Create a MongoClient to connect to the MongoDB server
client = MongoClient(MONGODB_URI)

# Confirm Python can reach the MongoDB server
client.admin.command("ping")
print("Connected to MongoDB successfully.")

# Name the database for this project
db = client["eudamed"]

# Select the collection where device records will be stored
devices_collection = db["devices"]

print("Database selected:", db.name)
print("Collection selected:", devices_collection.name)


# API FETCHING METHODS
# Fetch one page of device records
def fetch_one_page(page_number, page_size=5):
    response = polite_get(
        "devices/udiDiData",
        params={
            "page": page_number,
            "pageSize": page_size,
            "iso2Code": "en",
            "languageIso2Code": "en",
        },
    )

    return response.json()


# Fetch several pages of device records and combine them into one list
def fetch_all_pages(max_pages=2, page_size=5):
    # Create an empty list to store all devices
    all_devices = []

    # Start from the first page
    page_number = 0

    # Keep fetching until the page limit or final API page is reached
    while page_number < max_pages:
        page_data = fetch_one_page(
            page_number=page_number,
            page_size=page_size
        )

        all_devices.extend(page_data["content"])

        if page_data["last"]:
            break

        page_number += 1

    return all_devices


# Fetch the full detail record for one device using its uuid
def fetch_device_detail(uuid):
    response = polite_get(
        f"devices/udiDiData/{uuid}",
        params={"languageIso2Code": "en"}
    )

    return response.json()


# SAVE RECORDS TO MONGODB
# Save device records without creating duplicates
def save_devices(records):
    # Store the MongoDB instructions for every device record
    operations = []

    for record in records:
        # Use primaryDi as the stable device id where available
        # Fall back to uuid if the record has no primaryDi
        device_id = record.get("primaryDi") or record.get("uuid")

        if not device_id:
            print("Skipping record with no primaryDi or uuid")
            continue

        # Copy the API record before editing it
        record_to_save = record.copy()

        # Build cleaned fields before saving the record
        cleaned_fields = build_cleaned_fields(record_to_save)

        # Add the cleaned fields onto the record that will be saved
        record_to_save.update(cleaned_fields)

        # Save all fields except _id
        update_fields = {
            field_name: value
            for field_name, value in record_to_save.items()
            if field_name != "_id"
        }

        # Update the existing record or insert it if it is new
        operations.append(
            UpdateOne(
                {"_id": device_id},
                {"$set": update_fields},
                upsert=True
            )
        )

    if not operations:
        print("No valid records to save.")
        return

    result = devices_collection.bulk_write(operations, ordered=False)

    print("Bulk save complete.")
    print("Operations processed:", len(operations))
    print("Inserted:", result.upserted_count)
    print("Changed:", result.modified_count)


# RESUMABLE BACKFILL
# Check where a previous backfill run stopped
def load_next_page():
    # If there is no saved progress file yet, start from page 0
    if not PROGRESS_FILE.exists():
        return 0

    with PROGRESS_FILE.open("r", encoding="utf-8") as progress_handle:
        progress = json.load(progress_handle)

    return progress.get("next_page", 0)


# Save the page number that the backfill should fetch next
def save_next_page(next_page):
    progress = {"next_page": next_page}

    with PROGRESS_FILE.open("w", encoding="utf-8") as progress_handle:
        json.dump(progress, progress_handle, indent=2)

    print("Progress saved. Next page to fetch:", next_page)


# Fetch pages, save them to MongoDB, and remember progress
def backfill(max_pages, page_size):
    # Start from the page saved in crawl_progress.json
    current_page = load_next_page()

    # Count how many pages this run has processed
    pages_processed = 0

    while pages_processed < max_pages:
        print("Fetching page:", current_page)

        page_data = fetch_one_page(
            current_page,
            page_size=page_size
        )

        records = page_data["content"]

        save_devices(records)

        next_page = current_page + 1
        save_next_page(next_page)

        current_page = next_page
        pages_processed += 1

        if page_data["last"]:
            print("Reached the final EUDAMED page.")
            break


# DAILY INCREMENTAL UPDATE
# Look up the stored uuid for each primaryDi
def stored_versions(primary_dis):
    # Store results as: {primaryDi: stored_uuid}
    versions = {}

    if not primary_dis:
        return versions

    stored_documents = devices_collection.find(
        {"_id": {"$in": primary_dis}},
        {"_id": 1, "uuid": 1}
    )

    for document in stored_documents:
        versions[document["_id"]] = document.get("uuid")

    return versions


# Detect records that are new or have a changed uuid
def find_new_or_changed_records(records):
    primary_dis = []

    for record in records:
        primary_di = record.get("primaryDi")

        if primary_di:
            primary_dis.append(primary_di)

    stored_uuid_by_primary_di = stored_versions(primary_dis)

    new_or_changed_records = []

    for record in records:
        primary_di = record.get("primaryDi")
        feed_uuid = record.get("uuid")

        if not primary_di:
            continue

        stored_uuid = stored_uuid_by_primary_di.get(primary_di)

        if stored_uuid != feed_uuid:
            # Mark this record as needing detail enrichment later
            record_to_save = record.copy()
            record_to_save["enriched"] = False
            new_or_changed_records.append(record_to_save)

    return new_or_changed_records


# Fetch one page, detect changes, and save only new or changed records
def process_incremental_page(page_number, page_size):
    page_data = fetch_one_page(
        page_number,
        page_size=page_size
    )

    records = page_data["content"]

    new_or_changed_records = find_new_or_changed_records(records)

    print("Page checked:", page_number)
    print("Records checked:", len(records))
    print("New or changed records found:", len(new_or_changed_records))

    if new_or_changed_records:
        save_devices(new_or_changed_records)
    else:
        print("No new or changed records to save.")

    return {
        "changed_count": len(new_or_changed_records),
        "is_last_page": page_data.get("last", False)
    }


# Run the daily update and stop early after several unchanged pages
def incremental_update(max_pages=10, page_size=20, stop_after_unchanged=3):
    # Daily updates start from page 0 because the feed is newest-first
    page_number = 0

    pages_checked = 0
    unchanged_pages_in_a_row = 0

    while pages_checked < max_pages:
        page_result = process_incremental_page(
            page_number=page_number,
            page_size=page_size
        )

        pages_checked += 1

        changed_count = page_result["changed_count"]
        is_last_page = page_result["is_last_page"]

        if changed_count == 0:
            unchanged_pages_in_a_row += 1
        else:
            unchanged_pages_in_a_row = 0

        print("Unchanged pages in a row:", unchanged_pages_in_a_row)

        if unchanged_pages_in_a_row >= stop_after_unchanged:
            print(
                "Stopping early after unchanged pages:",
                unchanged_pages_in_a_row
            )
            break

        if is_last_page:
            print("Reached the final EUDAMED page.")
            break

        page_number += 1

    print("Incremental update complete.")
    print("Pages checked:", pages_checked)


# DEVICE DETAIL ENRICHMENT
# Detail fields selected for storage in MongoDB
DETAIL_FIELDS_TO_KEEP = [
    "sterile",
    "singleUse",
    "latex",
    "reprocessed",
    "sterilization",
    "cmrSubstance",
    "cmrSubstances",
    "endocrineDisruptor",
    "endocrineDisruptingSubstances",
    "versionDate",
    "lastUpdated",
]


# Extract only the selected detail fields from a full detail response
def extract_detail_fields(detail):
    selected_fields = {}

    for field_name in DETAIL_FIELDS_TO_KEEP:
        if field_name in detail:
            selected_fields[field_name] = detail[field_name]

    return selected_fields


# Enrich stored devices with selected detail fields
def enrich_devices(limit):
    devices_to_enrich = devices_collection.find(
        {
            "enriched": {"$ne": True},
            "uuid": {"$exists": True, "$ne": None}
        },
        {"uuid": 1}
    ).limit(limit)

    devices_checked = 0
    devices_enriched = 0
    devices_failed = 0

    for device in devices_to_enrich:
        devices_checked += 1

        device_id = device["_id"]
        uuid = device.get("uuid")

        if not uuid:
            devices_failed += 1
            print("Skipping device with no uuid:", device_id)
            continue

        try:
            detail = fetch_device_detail(uuid)

            selected_detail_fields = extract_detail_fields(detail)

            selected_detail_fields["enriched"] = True

            devices_collection.update_one(
                {"_id": device_id},
                {"$set": selected_detail_fields}
            )

            devices_enriched += 1
            print("Enriched device:", device_id)

        except Exception as error:
            devices_failed += 1
            print("Failed to enrich device:", device_id)
            print("Error:", error)

    print("\nEnrichment run complete.")
    print("Devices checked:", devices_checked)
    print("Devices enriched:", devices_enriched)
    print("Devices failed:", devices_failed)


# Count how many stored devices still need enrichment
def count_unenriched_devices():
    return devices_collection.count_documents(
        {
            "enriched": {"$ne": True},
            "uuid": {"$exists": True, "$ne": None}
        }
    )


# CLEAN EXISTING RECORDS AND REPORT DATA QUALITY
# Apply cleaning to a limited batch of existing records
def clean_devices(limit):
    devices_to_clean = devices_collection.find(
        {
            "$or": [
                {"riskClassLabel": {"$exists": False}},
                {"deviceStatusLabel": {"$exists": False}},
                {"manufacturerNameClean": {"$exists": False}}
            ],
            "riskClass.code": {"$exists": True},
            "deviceStatusType.code": {"$exists": True},
            "manufacturerName": {"$exists": True}
        },
        {
            "manufacturerName": 1,
            "riskClass": 1,
            "deviceStatusType": 1
        }
    ).limit(limit)

    devices_cleaned = 0

    for device in devices_to_clean:
        cleaned_fields = build_cleaned_fields(device)

        devices_collection.update_one(
            {"_id": device["_id"]},
            {"$set": cleaned_fields}
        )

        devices_cleaned += 1
        print("Cleaned device:", device["_id"])

    print("\nCleaning batch complete.")
    print("Devices cleaned:", devices_cleaned)


# Print a basic data-quality report
def data_quality_report():
    total_devices = devices_collection.count_documents({})

    enriched_devices = devices_collection.count_documents(
        {"enriched": True}
    )

    missing_uuid = 0
    missing_manufacturer = 0
    missing_risk_class = 0
    missing_device_status = 0

    missing_manufacturer_clean = 0
    missing_risk_class_label = 0
    missing_device_status_label = 0

    unusual_records = 0

    devices = devices_collection.find(
        {},
        {
            "uuid": 1,
            "manufacturerName": 1,
            "riskClass": 1,
            "deviceStatusType": 1,
            "enriched": 1,
            "manufacturerNameClean": 1,
            "riskClassCode": 1,
            "riskClassLabel": 1,
            "deviceStatusCode": 1,
            "deviceStatusLabel": 1
        }
    )

    for device in devices:
        record_has_unusual_shape = False

        if not device.get("uuid"):
            missing_uuid += 1

        manufacturer_name = device.get("manufacturerName")

        if not isinstance(manufacturer_name, str) or not manufacturer_name.strip():
            missing_manufacturer += 1

            if manufacturer_name is not None:
                record_has_unusual_shape = True

        risk_class = device.get("riskClass")

        if not isinstance(risk_class, dict) or not risk_class.get("code"):
            missing_risk_class += 1

            if risk_class is not None:
                record_has_unusual_shape = True

        device_status_type = device.get("deviceStatusType")

        if not isinstance(device_status_type, dict) or not device_status_type.get("code"):
            missing_device_status += 1

            if device_status_type is not None:
                record_has_unusual_shape = True

        if not device.get("manufacturerNameClean"):
            missing_manufacturer_clean += 1

        if not device.get("riskClassLabel"):
            missing_risk_class_label += 1

        if not device.get("deviceStatusLabel"):
            missing_device_status_label += 1

        if record_has_unusual_shape:
            unusual_records += 1

    print("\nData-quality report")
    print("Total devices:", total_devices)
    print("Enriched devices:", enriched_devices)

    print("\nMissing raw fields:")
    print("Missing uuid:", missing_uuid)
    print("Missing manufacturer:", missing_manufacturer)
    print("Missing risk class:", missing_risk_class)
    print("Missing device status:", missing_device_status)

    print("\nMissing cleaned fields:")
    print("Missing manufacturerNameClean:", missing_manufacturer_clean)
    print("Missing riskClassLabel:", missing_risk_class_label)
    print("Missing deviceStatusLabel:", missing_device_status_label)

    print("\nUnusual or broken records:", unusual_records)


# PIPELINE SUMMARY METHODS
# Count records that are still missing cleaned fields
def count_missing_cleaned_fields():
    return devices_collection.count_documents(
        {
            "$or": [
                {"riskClassLabel": {"$exists": False}},
                {"deviceStatusLabel": {"$exists": False}},
                {"manufacturerNameClean": {"$exists": False}}
            ]
        }
    )


# Get headline database counts for a run summary
def headline_counts():
    return {
        "total_devices": devices_collection.count_documents({}),
        "enriched_devices": devices_collection.count_documents({"enriched": True}),
        "not_enriched_devices": count_unenriched_devices(),
        "missing_cleaned_fields": count_missing_cleaned_fields()
    }


# Print the main count changes after a pipeline run
def print_run_summary(run_name, before_counts, after_counts):
    print("\n" + run_name + " summary")
    print("Total devices before:", before_counts["total_devices"])
    print("Total devices after:", after_counts["total_devices"])
    print(
        "New devices added:",
        after_counts["total_devices"] - before_counts["total_devices"]
    )

    print("\nEnrichment:")
    print("Enriched devices before:", before_counts["enriched_devices"])
    print("Enriched devices after:", after_counts["enriched_devices"])
    print(
        "Devices newly enriched:",
        after_counts["enriched_devices"] - before_counts["enriched_devices"]
    )

    print("\nCleaning:")
    print(
        "Missing cleaned fields before:",
        before_counts["missing_cleaned_fields"]
    )
    print(
        "Missing cleaned fields after:",
        after_counts["missing_cleaned_fields"]
    )
    print(
        "Devices newly cleaned:",
        before_counts["missing_cleaned_fields"]
        - after_counts["missing_cleaned_fields"]
    )


# AVAILABLE FIELD EXPORT
# Find field names without writing any device values to the output file
def collect_field_names(value, prefix=""):
    # Store every field path found in this value
    field_names = set()

    if isinstance(value, dict):
        for field_name, field_value in value.items():
            full_name = f"{prefix}.{field_name}" if prefix else field_name
            field_names.add(full_name)

            # Continue into nested dictionaries and lists
            field_names.update(
                collect_field_names(field_value, full_name)
            )

    elif isinstance(value, list):
        for item in value:
            # Use the same prefix because list indexes are not field names
            field_names.update(
                collect_field_names(item, prefix)
            )

    return field_names


# Fetch sample API records and write their field names to a Markdown file
def export_available_fields(
    output_filename="available_fields.md",
    list_sample_size=100,
    detail_sample_size=20
):
    print("\nAVAILABLE FIELD EXPORT STARTED")

    # Fetch a sample from the device-list endpoint
    page_data = fetch_one_page(
        page_number=0,
        page_size=max(list_sample_size, detail_sample_size)
    )

    list_records = page_data.get("content", [])[:list_sample_size]

    # Collect list endpoint field names
    list_field_names = set()

    for record in list_records:
        list_field_names.update(
            collect_field_names(record)
        )

    # Collect detail endpoint field names
    detail_field_names = set()
    detail_records_checked = 0
    detail_records_failed = 0

    for record in list_records:
        if detail_records_checked >= detail_sample_size:
            break

        uuid = record.get("uuid")

        if not uuid:
            continue

        try:
            detail = fetch_device_detail(uuid)
            detail_field_names.update(
                collect_field_names(detail)
            )
            detail_records_checked += 1

        except Exception as error:
            detail_records_failed += 1
            print("Failed to inspect detail fields for uuid:", uuid)
            print("Error:", error)

    # Fields created by this pipeline rather than returned by EUDAMED
    pipeline_added_fields = {
        "_id",
        "enriched",
        "manufacturerNameClean",
        "riskClassCode",
        "riskClassLabel",
        "deviceStatusCode",
        "deviceStatusLabel",
    }

    # Build a Markdown document containing names only
    lines = [
        "# Available EUDAMED Fields",
        "",
        "This file lists field names observed from sampled EUDAMED API responses.",
        "It contains field names only and does not include device values.",
        "",
        "## Device list endpoint fields",
        "",
    ]

    for field_name in sorted(list_field_names):
        lines.append(f"- `{field_name}`")

    lines.extend([
        "",
        "## Device detail endpoint fields",
        "",
    ])

    for field_name in sorted(detail_field_names):
        lines.append(f"- `{field_name}`")

    lines.extend([
        "",
        "## Fields added by the pipeline",
        "",
    ])

    for field_name in sorted(pipeline_added_fields):
        lines.append(f"- `{field_name}`")

    lines.extend([
        "",
        "## Sampling summary",
        "",
        f"- List records inspected: {len(list_records)}",
        f"- Detail records inspected: {detail_records_checked}",
        f"- Detail requests failed: {detail_records_failed}",
        "",
    ])

    # Save the field list in the project folder
    output_path = Path(__file__).with_name(output_filename)
    output_path.write_text("\n".join(lines), encoding="utf-8")

    print("Available field file created:", output_path.name)
    print("List field names found:", len(list_field_names))
    print("Detail field names found:", len(detail_field_names))
    print("AVAILABLE FIELD EXPORT COMPLETE")