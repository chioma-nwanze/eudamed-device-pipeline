# Import requests library
# Requests lets python communicate with API's
# import requests
from pprint import pprint
from api_client import polite_get

# Storing the main EUDAMED API URL in a variable
BASE_API_URL = "https://ec.europa.eu/tools/eudamed/api/"

# TASK 1
# (Phase 3)Fetch one page of device records using the shared polite API helper.
def fetch_one_page(page_number, page_size=5):
    # Ask the shared helper to request the device-list endpoint safely.
    response = polite_get(
        "devices/udiDiData",
        params={
            "page": page_number,
            "pageSize": page_size,
            "iso2Code": "en",
            "languageIso2Code": "en",
        },
    )
    # polite_get has already handled delays, retries, and error checks.
    # Convert the successful JSON response into Python data
    return response.json()

# TASK 2
# Fetching all pages of data (as a function)

# Ammend existing function to fetch all pages of data from EUDAMED
def fetch_all_pages(max_pages=2):
    # Create an empty list to store all the devices
    all_devices = []

    # Starting from the first page
    page_number = 0

    # Loop until we reach the last page or the maximum number of pages
    while page_number < max_pages:
        # Fetch the current page of data
        page_data = fetch_one_page(page_number)

        # Add the devices from this page to the list of all devices
        all_devices.extend(page_data["content"])

        # Check if this is the last page
        if page_data["last"]:
            break

        # Move to the next page
        page_number += 1

    # Return the combined list of devices from all fetched pages.
    return all_devices

# TASK 3
# (Phase 3) Fetch one device's detailed record using the shared polite API helper
def fetch_device_detail(uuid):
    # Ask the shared helper to request this specific device safely.
    response = polite_get(
        f"devices/udiDiData/{uuid}",
        params={"languageIso2Code": "en"},
    )

    # Convert the successful JSON response into Python data.
    return response.json()

if __name__ == "__main__":
    all_devices = fetch_all_pages(max_pages=2) # save the returned list outside the function
    print("\nFinished.")
    print("Total devices collected:", len(all_devices))

# Printing a couple of feilds for the first device in the combined list
# Select the first device from the combined list.
    first_device = all_devices[0]

    print("\nFirst device summary:")
    print("UUID:", first_device["uuid"])
    print("Manufacturer:", first_device["manufacturerName"])
    print("Trade name:", first_device["tradeName"])

# Testing the function by choosing a device 
    second_device_uuid = all_devices[1]["uuid"] # Get the UUID of the second device in the combined list
    second_device_detail = fetch_device_detail(second_device_uuid) # Fetch the detailed data for that device

# Comparing the basic list record with the detailed record for the second device
    second_device = all_devices[1]
# Not specifying any feilds, all printed with indentation and sorted by key name
    print("\nLIST RECORD:") # short summary when browsing a large list of devices
    pprint(second_device, sort_dicts=False)
    print("\nDETAIL RECORD:") # full detail when looking at a single device
    pprint(second_device_detail, sort_dicts=False)

# Further comparison of feild names between the list record and the detail record for the second device
    list_fields = set(second_device.keys())
    detail_fields = set(second_device_detail.keys())

    print("\nNumber of fields in list record:", len(list_fields))
    print("Number of fields in detail record:", len(detail_fields))

if __name__ == "__main__":
    fetch_all_pages(max_pages=2)
    print("\nFields that appear in the detail record but not the list record:")
    pprint(sorted(detail_fields - list_fields))
