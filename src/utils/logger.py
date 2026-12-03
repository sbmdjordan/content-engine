"""Logging setup with rotating file handler and console output."""

import logging
import os
from logging.handlers import RotatingFileHandler


def setup_logger(name, log_file="logs/scraper.log", level="INFO", console_level=None, max_bytes=10485760, backup_count=5):
    """
    Set up a logger with rotating file handler and console output.

    Args:
        name: Logger name
        log_file: Path to log file
        level: Logging level
        max_bytes: Max bytes per log file before rotation
        backup_count: Number of rotated log files to keep

    Returns:
        Configured logger instance
    """
    logger = logging.getLogger(name)

    # Avoid adding duplicate handlers
    if logger.handlers:
        return logger

    logger.setLevel(getattr(logging, level.upper(), logging.INFO))
    # this logger gets its own handlers below; don't also bubble to root (double prints)
    logger.propagate = False

    formatter = logging.Formatter(
        "%(asctime)s - %(name)s - %(levelname)s - %(message)s"
    )

    # Console handler
    console_handler = logging.StreamHandler()
    console_handler.setFormatter(formatter)
    if console_level:
        console_handler.setLevel(getattr(logging, console_level.upper(), logging.WARNING))
    logger.addHandler(console_handler)

    # File handler (create directory if needed)
    log_dir = os.path.dirname(log_file)
    if log_dir:
        os.makedirs(log_dir, exist_ok=True)

    file_handler = RotatingFileHandler(
        log_file, maxBytes=max_bytes, backupCount=backup_count, encoding="utf-8"
    )
    file_handler.setFormatter(formatter)
    logger.addHandler(file_handler)

    # Also configure root logger so sub-module logs appear
    root_logger = logging.getLogger()
    if not root_logger.handlers:
        root_logger.setLevel(getattr(logging, level.upper(), logging.INFO))
        root_logger.addHandler(console_handler)
        root_logger.addHandler(file_handler)

    return logger
