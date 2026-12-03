"""Schedules and limits that the pull and the admin page share."""

from __future__ import annotations

PAGE_SIZE = 40
MAX_IMPORTS_PER_RUN = 100
MAX_OBJECT_BYTES = 40 * 1024 * 1024
MAX_PULL_ATTEMPTS = 5

# (minutes, dropdown label, sentence fragment)
INTERVAL_CHOICES: tuple[tuple[int, str, str], ...] = (
    (15, "Every 15 minutes", "every 15 minutes"),
    (30, "Every 30 minutes", "every 30 minutes"),
    (60, "Hourly", "hourly"),
    (120, "Every 2 hours", "every 2 hours"),
    (360, "Every 6 hours", "every 6 hours"),
    (1440, "Once a day", "once a day"),
)
INTERVAL_MINUTES = {item[0] for item in INTERVAL_CHOICES}
DEFAULT_INTERVAL_MINUTES = 60

BOXES: tuple[tuple[str, str], ...] = (
    ("inbox", "Inbox"),
    ("unread", "Unread"),
    ("starred", "Starred"),
)


def interval_phrase(minutes: int) -> str:
    for value, _label, phrase in INTERVAL_CHOICES:
        if value == minutes:
            return phrase
    return "on the saved schedule"


def interval_label(minutes: int) -> str:
    for value, label, _phrase in INTERVAL_CHOICES:
        if value == minutes:
            return label
    return "Custom"
