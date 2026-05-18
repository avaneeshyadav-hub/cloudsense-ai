"""
Structured logging configuration.

Sets up a consistent logger (format, level, handlers) for the entire
backend.  Import `logger` from this module instead of using print()
or creating ad-hoc logging.Logger instances.
"""

import logging
import sys

from app.config import settings

LOG_FORMAT = "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s"

level = logging.DEBUG if settings.app_env == "development" else logging.INFO

logging.basicConfig(format=LOG_FORMAT, level=level, stream=sys.stdout)

logger = logging.getLogger("cloudsense")
