"""Kinds of Facebook page the browser can end up on."""

from __future__ import annotations

from enum import Enum


class PageState(str, Enum):
    """What the current page lets the app do."""

    OK = "OK"
    LOGIN_REQUIRED = "LOGIN_REQUIRED"
    CHALLENGED = "CHALLENGED"
    GROUP_UNAVAILABLE = "GROUP_UNAVAILABLE"
