"""Uploads: secrets.py keeps the sign-ins, youtube.py signs in and uploads. Only the web page's buttons start an upload."""


class UploadError(Exception):
    """Plain text for the owner. Never holds a token, a code or a client secret."""
