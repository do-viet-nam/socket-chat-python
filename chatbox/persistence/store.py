"""Public storage facade. One connection per operation in its calling thread."""

from pathlib import Path
from chatbox.config import DEFAULT_DB
from .accounts import AccountsMixin
from .messages import MessagesMixin
from .social import SocialMixin
from .schema import initialize_schema
from chatbox.runtime.deadlines import DeadlineLock
from chatbox.runtime.database import connect_database


class ChatStore(AccountsMixin, MessagesMixin, SocialMixin):
    def __init__(self, path=DEFAULT_DB):
        self.path = Path(path).resolve()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.write_lock = DeadlineLock(reentrant=True)
        initialize_schema(self)

    def connect(self):
        return connect_database(self.path)
