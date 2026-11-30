"""Loads everything that says what Pi-hole should contain, from files and secrets.

The only reader of the config files. The rest of the sync is handed the result
and does not know which parts came from a Secret. How to reach Pi-hole is not
here: sync.py owns that.
"""

import re

import yaml

_PLACEHOLDER = re.compile(r"\{(\w+)\}")


def load(config_path, clients_path, environ):
    """Return the desired state: the global config, with the site's clients under `clients`.

    A `{NAME}` in a list's URL becomes the environment variable NAME, so a URL
    that carries a key can be in the repo without it. No dollar sign in front:
    this file and the config ship in a ConfigMap, where Flux would try to
    substitute it, comments included, and fail on a name it does not know.

    The clients file is required. A missing one would read as "no clients
    desired" and sync_clients() would delete every client the site has.

    Raises ValueError for a placeholder whose variable is unset or empty, rather
    than replacing a working list with a URL that cannot be fetched.
    """
    with open(config_path) as f:
        cfg = yaml.safe_load(f)
    with open(clients_path) as f:
        cfg["clients"] = (yaml.safe_load(f) or {}).get("clients") or []

    for entry in cfg.get("block_lists", []) + cfg.get("allow_lists", []):
        entry["url"] = _expand(entry["url"], environ)
    return cfg


def _expand(url, environ):
    """Fill in the URL's placeholders from the environment."""

    def value(match):
        if not environ.get(match[1]):
            raise ValueError(f"{url} needs the environment variable {match[1]}")
        return environ[match[1]]

    return _PLACEHOLDER.sub(value, url)
