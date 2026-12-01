"""Start the web app. Implementation: chatbox/http/."""

from chatbox.http.application import Application
from chatbox.http.handler import make_http, Handler
from chatbox.http.cli import main

if __name__ == "__main__":
    main()
