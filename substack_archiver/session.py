from __future__ import annotations

import logging
from http.cookiejar import MozillaCookieJar

import requests

from substack_archiver.config import USER_AGENT, Config

log = logging.getLogger(__name__)


def make_session(cfg: Config) -> requests.Session:
    jar = MozillaCookieJar(str(cfg.COOKIES_FILE))
    jar.load(ignore_discard=True, ignore_expires=True)

    session = requests.Session()
    session.cookies = jar
    session.headers.update({"User-Agent": USER_AGENT})
    log.debug("Loaded cookies from %s", cfg.COOKIES_FILE)
    return session
