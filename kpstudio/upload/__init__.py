"""Uploads: secrets.py keeps the sign-ins, youtube.py, facebook.py and tiktok.py (a try, off by default) sign in and upload, panel.py is the page. Only the web page's buttons start an upload."""


class UploadError(Exception):
    """Plain text for the owner. Never holds a token, a code or a client secret."""
