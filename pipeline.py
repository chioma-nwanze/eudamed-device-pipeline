# FINAL EUDAMED PIPELINE
# This file controls the two main pipeline run modes:
# first-time setup and daily update

import sys
from pipeline_helpers import (
    backfill,
    clean_devices,
    data_quality_report,
    enrich_devices,
    export_available_fields,
    headline_counts,
    incremental_update,
    print_run_summary,
)

# FIRST-TIME SETUP
# Small default limits are used for safe testing
# These values can be increased later for larger runs
def first_time_setup(
    backfill_pages=2,
    page_size=20,
    detail_limit=20,
    clean_limit=20
):
    print("\nFIRST-TIME SETUP STARTED")

    before_counts = headline_counts()

    # Step 1: Run a small backfill
    # Records are cleaned before saving because save_devices handles cleaning
    print("\nStep 1: Running backfill")
    backfill(
        max_pages=backfill_pages,
        page_size=page_size
    )

    # Step 2: Enrich detail fields for stored devices
    print("\nStep 2: Running detail enrichment")
    enrich_devices(limit=detail_limit)

    # Step 3: Clean existing records still missing cleaned fields
    print("\nStep 3: Running cleaning")
    clean_devices(limit=clean_limit)

    # Step 4: Print the data-quality report
    print("\nStep 4: Running data-quality report")
    data_quality_report()

    after_counts = headline_counts()

    # Print the final before-and-after summary
    print_run_summary(
        "First-time setup",
        before_counts,
        after_counts
    )

    print("\nFIRST-TIME SETUP COMPLETE")


# DAILY UPDATE
# Small default limits are used for safe testing
# These values can be increased later for larger runs
def daily_update(
    max_pages=5,
    page_size=20,
    stop_after_unchanged=3,
    detail_limit=20,
    clean_limit=20
):
    print("\nDAILY UPDATE STARTED")

    before_counts = headline_counts()

    # Step 1: Check newest EUDAMED records for new or changed devices
    # New or changed records are cleaned before saving
    print("\nStep 1: Running incremental update")
    incremental_update(
        max_pages=max_pages,
        page_size=page_size,
        stop_after_unchanged=stop_after_unchanged
    )

    # Step 2: Enrich devices that are new, changed, or not yet enriched
    print("\nStep 2: Running detail enrichment")
    enrich_devices(limit=detail_limit)

    # Step 3: Clean records still missing cleaned fields
    print("\nStep 3: Running cleaning")
    clean_devices(limit=clean_limit)

    # Step 4: Print the data-quality report
    print("\nStep 4: Running data-quality report")
    data_quality_report()

    after_counts = headline_counts()

    # Print the final before-and-after summary
    print_run_summary(
        "Daily update",
        before_counts,
        after_counts
    )

    print("\nDAILY UPDATE COMPLETE")


# COMMAND LINE ENTRY POINT
if __name__ == "__main__":
    # Show the available commands when no run mode is provided
    if len(sys.argv) < 2:
        print("Choose a run mode:")
        print("python pipeline.py first_time")
        print("python pipeline.py daily")
        print("python pipeline.py fields")

    # Run the first-time setup workflow
    elif sys.argv[1] == "first_time":
        first_time_setup()

    # Run the daily update workflow
    elif sys.argv[1] == "daily":
        daily_update()

    # Create the file containing retrievable field names
    elif sys.argv[1] == "fields":
        export_available_fields()

    # Show an error when the run mode is not recognised
    else:
        print("Unknown run mode:", sys.argv[1])
        print("Use one of:")
        print("python pipeline.py first_time")
        print("python pipeline.py daily")
        print("python pipeline.py fields")