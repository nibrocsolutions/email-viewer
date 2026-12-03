"""Request errors that the pages know how to explain."""

from __future__ import annotations


class AuthRedirect(Exception):
    def __init__(self, next_url: str):
        self.next_url = next_url
        super().__init__(next_url)


class FormExpired(Exception):
    def __init__(self, message: str = "Refresh the page and try again."):
        self.message = message
        super().__init__(message)
