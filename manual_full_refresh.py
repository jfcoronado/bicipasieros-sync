import logging
from azure.storage.blob import BlobServiceClient
# Import the batch_process function from your existing script
from main_script import batch_process
from config import (
    ACTIVITIES_BLOB_NAME,
    AZURE_STORAGE_CONNECTION_STRING,
    AZURE_STORAGE_CONTAINER,
)

# Setup logging to see progress in the console
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')

def force_full_refresh():
    logging.info("Starting manual full refresh sequence...")

    # 1. Connect to Azure Storage
    blob_service_client = BlobServiceClient.from_connection_string(
        AZURE_STORAGE_CONNECTION_STRING
    )
    activities_blob_client = blob_service_client.get_blob_client(
        container=AZURE_STORAGE_CONTAINER, blob=ACTIVITIES_BLOB_NAME
    )

    # 2. Delete the existing cache file
    # This forces main_script.py to treat the next run as a fresh start for the year
    if activities_blob_client.exists():
        logging.info(f"Deleting existing cache blob: {ACTIVITIES_BLOB_NAME}")
        activities_blob_client.delete_blob()
        logging.info("Cache deleted successfully.")
    else:
        logging.info("No existing cache found. Proceeding with full fetch.")

    # 3. Run the batch process
    # Since the cache is gone, this will fetch all activities from Jan 1st of the current year
    logging.info("Triggering batch_process()...")
    try:
        batch_process()
        logging.info("Full refresh completed successfully. Leaderboards and cache have been rebuilt.")
    except Exception:
        logging.exception("An error occurred during the refresh.")
        raise

if __name__ == "__main__":
    force_full_refresh()
