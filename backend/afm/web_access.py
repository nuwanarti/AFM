"""Validate the single explicitly trusted HTTPS origin for a private reverse proxy."""
from urllib.parse import urlsplit


def external_origin(value):
    """Return a canonical HTTPS origin/hostname, or reject broad and ambiguous trust settings.

    This only admits a configured host and browser origin. Authentication and
    public access are not enabled by this setting; use a private Tailscale Serve.
    """
    if value is None:
        return None, None
    parsed = urlsplit(value)
    hostname = parsed.hostname
    if (not value or value != value.strip() or parsed.scheme != 'https' or not hostname
            or parsed.username is not None or parsed.password is not None
            or parsed.path not in ('', '/') or parsed.query or parsed.fragment
            or '*' in hostname or any(character.isspace() for character in value)):
        raise ValueError('External origin must be one exact HTTPS origin without credentials, path or wildcard.')
    hostname = hostname.encode('idna').decode('ascii').lower()
    port = parsed.port
    if port is not None and not 1 <= port <= 65535:
        raise ValueError('External origin port is invalid.')
    authority = hostname if port in (None, 443) else f'{hostname}:{port}'
    return f'https://{authority}', hostname
