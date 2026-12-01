"""Compatibility imports. Edit chatbox/persistence/."""

import secrets
from chatbox.config import DEFAULT_DB
from chatbox.persistence.store import ChatStore
from chatbox.persistence.common import DataError, ITERATIONS, validate_credentials
