"""Run the same batch process locally using environment-based configuration."""

import logging

from main_script import batch_process


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s",
    handlers=[logging.StreamHandler(), logging.FileHandler("debug.log")],
)


if __name__ == "__main__":
    logging.info("Starting local batch process...")
    batch_process()
    logging.info("Local batch process finished.")
