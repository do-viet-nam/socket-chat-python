"""Explicit public file allowlist: never expose code, database or arbitrary paths."""

ASSETS = {
    "/": "index.html",
    "/index.html": "index.html",
    "/styles.css": "styles.css",
    "/app.js": "app.js",
}
for name in (
    "state",
    "dom",
    "api",
    "auth",
    "conversations",
    "social",
    "emoji",
    "realtime",
):
    ASSETS["/js/" + name + ".js"] = "js/" + name + ".js"
