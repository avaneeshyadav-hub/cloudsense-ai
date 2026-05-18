import os
import sys
import time
from fastmcp import Context
from loguru import logger
from pathlib import Path
from typing import Any, Dict, Optional

def get_logger(name: str):
    """Get a logger instance with the specified name.

    Args:
        name: The name for the logger context, typically __name__

    Returns:
        Configured Loguru logger instance with name context
    """
    return logger.bind(name=name)