"""Run persisted HTML-to-MP4 exports independently of the API."""
import asyncio
import logging

from app.config import Settings
from app.studio.html_reel import ReelExports


def main():
    logging.basicConfig(level=logging.INFO)
    settings = Settings(_env_file=None)
    try:
        asyncio.run(ReelExports(inline=False).run_pending(settings.data_dir.resolve()))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
