"""Real HTTP -> TCP -> SQLite integration tests, isolated temporary data."""

import http.client
import json
from pathlib import Path
import tempfile
import threading
import unittest
from urllib.parse import quote
from web_app import Application, make_http
from test_support import PASSWORD


class WebTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.app = Application(Path(self.tmp.name) / "web.db", tcp_port=0)
        self.http = make_http(self.app, port=0)
        self.runner = threading.Thread(target=self.http.serve_forever)
        self.runner.start()

    def tearDown(self):
        self.http.shutdown()
        self.http.server_close()
        self.runner.join()
        self.app.close()
        self.tmp.cleanup()

    def call(self, method, path, data=None, cookie="", custom=True):
        c = http.client.HTTPConnection("127.0.0.1", self.http.server_port, timeout=15)
        headers = {"Cookie": cookie}
        if custom:
            headers.update(
                {"Content-Type": "application/json", "X-Chatbox-Client": "web"}
            )
        body = json.dumps(data) if data is not None else None
        c.request(method, path, body=body, headers=headers)
        r = c.getresponse()
        raw = r.read()
        status = r.status
        cookie = r.getheader("Set-Cookie")
        contenttype = r.getheader("Content-Type", "")
        c.close()
        return (
            status,
            json.loads(raw) if "application/json" in contenttype else raw,
            cookie,
        )

    def account(self, name):
        self.assertEqual(
            self.call(
                "POST", "/api/register", {"username": name, "password": PASSWORD}
            )[0],
            200,
        )
        code, r, cookie = self.call(
            "POST", "/api/login", {"username": name, "password": PASSWORD}
        )
        self.assertEqual(code, 200, r)
        self.assertIn("HttpOnly", cookie)
        self.assertIn("SameSite=Strict", cookie)
        return cookie.split(";")[0]

    def state(self, ck, target=""):
        code, r, _ = self.call(
            "GET", "/api/state?target=" + quote(target, safe=""), cookie=ck
        )
        self.assertEqual(code, 200, r)
        return r

    def action(self, ck, action, **data):
        return self.call("POST", "/api/social", {"action": action, **data}, ck)

    def friends(self, a, b):
        ai = self.state(a)["user"]["id"]
        bi = self.state(b)["user"]["id"]
        self.assertEqual(self.action(a, "friend_request", user_id=bi)[0], 200)
        self.assertEqual(self.action(b, "friend_accept", user_id=ai)[0], 200)

    def test_auth_static_and_boundary(self):
        self.assertEqual(self.call("GET", "/")[0], 200)
        self.assertEqual(self.call("GET", "/api/state")[0], 401)
        self.assertEqual(self.call("GET", "/data/chat.db")[0], 404)
        self.assertEqual(
            self.call(
                "POST",
                "/api/register",
                {"username": "Nam", "password": PASSWORD},
                custom=False,
            )[0],
            403,
        )
        cookie = self.account("Nam")
        state = self.state(cookie)
        self.assertEqual(state["user"]["username"], "Nam")
        self.assertRegex(state["user"]["tag"], r"^\d{5}$")
        self.assertEqual(state["rooms"], [])
        self.assertEqual(state["people"], [])
        self.assertEqual(self.call("POST", "/api/logout", {}, cookie)[0], 200)
        self.assertEqual(self.call("GET", "/api/state", cookie=cookie)[0], 401)
        self.assertEqual(
            self.call("POST", "/api/login", {"username": "Nam", "password": PASSWORD})[
                0
            ],
            200,
        )

    def test_friend_request_acceptance_and_private_chat(self):
        a, b, c = self.account("Nam"), self.account("Lan"), self.account("Other")
        au, bu, cu = [self.state(k)["user"] for k in (a, b, c)]
        target = "#" + bu["tag"]
        self.assertEqual(
            self.call("POST", "/api/send", {"target": target, "content": "blocked"}, a)[
                1
            ]["error"],
            "FRIEND_REQUIRED",
        )
        self.assertEqual(self.action(a, "find", handle=target)[1]["id"], bu["id"])
        self.assertEqual(self.action(a, "friend_request", user_id=bu["id"])[0], 200)
        self.assertEqual(self.state(b)["requests"][0]["relationship"], "incoming")
        self.assertEqual(self.state(c)["requests"], [])
        self.assertEqual(
            self.action(a, "friend_accept", user_id=bu["id"])[1]["error"],
            "REQUEST_FORBIDDEN",
        )
        self.assertEqual(
            self.action(c, "friend_accept", user_id=au["id"], actor_id=bu["id"])[1][
                "error"
            ],
            "REQUEST_FORBIDDEN",
        )
        self.assertEqual(self.action(b, "friend_accept", user_id=au["id"])[0], 200)
        text = "<img src=x onerror=alert(1)> Xin chào 😀"
        self.assertEqual(
            self.call("POST", "/api/send", {"target": target, "content": text}, a)[0],
            200,
        )
        self.assertEqual(
            self.call(
                "POST",
                "/api/send",
                {"target": "#" + au["tag"], "content": "Đã nhận!"},
                b,
            )[0],
            200,
        )
        self.assertEqual(len(self.state(a, target)["messages"]), 2)
        self.assertEqual(self.state(a, target)["messages"][0]["content"], text)
        self.assertEqual(self.state(c, target)["messages"], [])
        self.assertEqual(self.state(c)["conversations"], [])
        self.call("POST", "/api/logout", {}, b)
        self.assertEqual(
            self.call("POST", "/api/send", {"target": target, "content": "offline"}, a)[
                0
            ],
            200,
        )
        self.assertEqual(len(self.state(a, target)["messages"]), 3)

    def test_private_group_hidden_membership_add_leave(self):
        a, b, c = self.account("Nam"), self.account("Lan"), self.account("Other")
        au, bu, cu = [self.state(k)["user"] for k in (a, b, c)]
        self.friends(a, b)
        self.friends(a, c)
        code, r, _ = self.action(
            a, "group_create", name="Nhóm kín", member_ids=[bu["id"]]
        )
        self.assertEqual(code, 200, r)
        key = r["key"]
        self.assertEqual(
            self.call(
                "POST", "/api/send", {"target": key, "content": "Bí mật nhóm"}, a
            )[0],
            200,
        )
        self.assertEqual(len(self.state(b, key)["messages"]), 1)
        self.assertEqual(self.state(c)["rooms"], [])
        self.assertFalse(any(x["group"] for x in self.state(c)["conversations"]))
        self.assertEqual(
            self.call("GET", "/api/info?target=" + quote(key), cookie=c)[0], 403
        )
        for route, data in [
            ("/api/select", {"target": key}),
            ("/api/send", {"target": key, "content": "hack"}),
        ]:
            self.assertEqual(
                self.call("POST", route, data, c)[1]["error"], "GROUP_FORBIDDEN"
            )
        self.assertEqual(
            self.action(c, "group_add", target=key, user_id=cu["id"])[1]["error"],
            "GROUP_FORBIDDEN",
        )
        self.assertEqual(
            self.action(a, "group_add", target=key, user_id=cu["id"])[0], 200
        )
        info = self.call("GET", "/api/info?target=" + quote(key), cookie=c)[1]
        self.assertEqual(info["count"], 3)
        self.call("POST", "/api/logout", {}, b)
        self.assertEqual(
            self.call("GET", "/api/info?target=" + quote(key), cookie=a)[1]["count"], 3
        )
        self.assertEqual(self.action(a, "group_leave", target=key)[0], 200)
        self.assertEqual(self.state(a)["rooms"], [])
        self.assertEqual(self.state(a, key)["messages"], [])
        self.assertEqual(
            self.call("GET", "/api/info?target=" + quote(key), cookie=a)[0], 403
        )
        self.assertEqual(
            self.call(
                "POST", "/api/send", {"target": key, "content": "after leave"}, a
            )[1]["error"],
            "GROUP_FORBIDDEN",
        )
        self.assertNotEqual(
            self.call("GET", "/api/info?target=" + quote(key), cookie=c)[1]["owner_id"],
            au["id"],
        )

    def test_display_names_profiles_are_separate_from_login(self):
        a, b = self.account("LoginA"), self.account("LoginB")
        au, bu = [self.state(k)["user"] for k in (a, b)]
        for ck in (a, b):
            self.assertEqual(
                self.action(
                    ck, "edit_profile", display_name="Thành Nguyễn", bio="Xin chào!"
                )[0],
                200,
            )
        ua, ub = [self.state(k)["user"] for k in (a, b)]
        self.assertEqual(ua["display_name"], ub["display_name"])
        self.assertNotEqual(ua["tag"], ub["tag"])
        self.assertEqual(ua["tag"], au["tag"])
        self.assertEqual(ub["id"], bu["id"])
        profile = self.call("GET", "/api/info?user_id=" + str(bu["id"]), cookie=a)[1]
        self.assertNotIn("username", profile)
        self.assertNotIn("password_hash", profile)
        self.assertEqual(profile["bio"], "Xin chào!")
        self.action(a, "edit_profile", display_name="Changed", bio="", user_id=bu["id"])
        self.assertEqual(self.state(b)["user"]["display_name"], "Thành Nguyễn")
        self.assertEqual(
            self.action(a, "find", handle="#" + au["tag"])[1]["display_name"], "Changed"
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
