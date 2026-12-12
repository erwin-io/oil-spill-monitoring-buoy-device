"""Password-protected local AP, small bounded HTTP form, and STA fallback."""
import json
import os

PATH = "/blueguard-wifi.json"
AP_PASSWORD_PATH = "/blueguard-ap.json"
DEFAULT_AP_PASSWORD = "12345678"


def valid_ap_password(password):
    return (isinstance(password, str) and 8 <= len(password) <= 63
            and all(32 <= ord(c) <= 126 for c in password))


def load_ap_password(fallback, path=AP_PASSWORD_PATH):
    """Existing devices keep their saved password until explicitly changed."""
    try:
        with open(path) as f:
            data = json.load(f)
    except OSError as exc:
        if not exc.args or exc.args[0] != 2:
            raise
        password = fallback
    else:
        if not isinstance(data, dict) or set(data) != {"password"}:
            raise ValueError("Invalid AP password store")
        password = data["password"]
    if not valid_ap_password(password):
        raise ValueError("Invalid AP password")
    return password


def save_ap_password(password, path=AP_PASSWORD_PATH):
    """USB recovery or authenticated portal change; separate from STA and mode."""
    if not valid_ap_password(password):
        raise ValueError("AP password must be 8–63 printable ASCII characters")
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump({"password": password}, f)
    if hasattr(os, "replace"):
        os.replace(tmp, path)
    else:
        os.rename(tmp, path)
    if hasattr(os, "sync"):
        os.sync()


def validate_ap_change(fields, current):
    if fields.get("current") != current:
        raise ValueError("Current AP password is incorrect")
    password = fields.get("new", "")
    if not valid_ap_password(password):
        raise ValueError("Use 8–63 printable ASCII characters")
    if password != fields.get("repeat"):
        raise ValueError("New passwords do not match")
    if password == DEFAULT_AP_PASSWORD or password == current:
        raise ValueError("Choose a different, non-default password")
    return password


def load_wifi():
    try:
        with open(PATH) as f:
            data = json.load(f)
        ssid, password = data["ssid"], data["password"]
        if not 1 <= len(ssid.encode()) <= 32 or not 0 <= len(password) <= 63:
            return None
        return ssid, password
    except (OSError, ValueError, KeyError, TypeError):
        return None


def decode(value):
    value = value.replace(b"+", b" ")
    out = bytearray()
    i = 0
    while i < len(value):
        if value[i] == 37:
            if i + 2 >= len(value):
                raise ValueError("Bad percent escape")
            out.append(int(value[i+1:i+3], 16))
            i += 3
        else:
            out.append(value[i])
            i += 1
    return out.decode("utf-8")


def escape(value):
    return str(value).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;").replace("'", "&#39;")


def page(control, token, default_password=False):
    hidden = '<input type="hidden" name="token" value="' + token + '">'
    html = '<!doctype html><meta name="viewport" content="width=device-width, initial-scale=1"><title>BlueGuard</title><style>body{font:16px sans-serif;max-width:620px;margin:24px auto;padding:12px;color:#123345}section{border:1px solid #bacbd2;border-radius:10px;padding:14px;margin:12px 0}input,select,button{box-sizing:border-box;width:100%;padding:10px;margin:5px 0}button{background:#075b78;color:white;border:0;border-radius:6px}small{display:block}pre{white-space:pre-wrap}</style><h1>BlueGuard Buoy</h1>'
    html += '<section><h2>Access point (AP) password</h2><p>Change the password for connecting directly to BlueGuard. This does not change your router Wi-Fi password. Reconnect using the new password after saving.</p><form method="post" action="/ap-password">' + hidden + '<label>Current AP password<input name="current" type="password" required maxlength="63" autocomplete="current-password"></label><label>New AP password<input name="new" type="password" required minlength="8" maxlength="63" autocomplete="new-password"></label><label>Confirm new password<input name="repeat" type="password" required minlength="8" maxlength="63" autocomplete="new-password"></label><small>Use a unique password of at least 12 characters if possible.</small><button>Save AP password</button></form></section>'
    if default_password:
        return (html + '<p>The factory AP password is public. Change it before using STA setup or maintenance controls.</p>').encode()
    html += '<section><h2>Wi-Fi (STA)</h2><form method="post" action="/">' + hidden + '<label>Wi-Fi name<input name="ssid" required maxlength="32"></label><label>Password<input name="password" type="password" maxlength="63"></label><button>Save Wi-Fi</button></form></section>'
    if control is None:
        return (html + '<p>Serial maintenance session: use Thonny for operations.</p>').encode()
    state = control.snapshot()
    html += '<section><h2>Mode: ' + escape(state["mode"]) + '</h2><p>' + ('Busy / queued' if state["busy"] or state["pending"] else 'Idle') + '</p><pre>' + escape(state["message"]) + '</pre><a href="/">Refresh status</a><small>Refresh to see current progress. Do not resubmit while busy.</small></section>'
    def form(action, title, warning, inputs=""):
        return '<section><h3>' + title + '</h3><p>' + warning + '</p><form method="post" action="/control">' + hidden + '<input type="hidden" name="action" value="' + action + '">' + inputs + '<label>Type YES after checking safety<input name="confirm" required maxlength="3"></label><button>' + title + '</button></form></section>'
    if state["mode"] == "AUTO":
        html += form("maintenance", "Pause auto / enter maintenance", "Stops sampling and commands pump OFF before maintenance.")
    else:
        html += form("stop", "Stop operation", "Cancel current or queued maintenance operation.")
        if not state["busy"] and not state["pending"] and not state["fault"]:
            html += form("auto", "Resume automatic monitoring", "Reconnect and prime rated pump; verify safe enclosed UV and water path before starting.")
            base = '<label>Independent sample ID<input name="group" maxlength="96" required></label><label>Acquisitions<input name="count" type="number" min="1" max="30" value="3" required></label>'
            water = '<label>Water type<select name="water"><option>DISTILLED</option><option>TAP</option><option>CLEAN_SEAWATER</option></select></label>'
            html += form("water", "Clean-water calibration", "Confirm entire wetted path is oil-free, primed and UV enclosed.", base + water)
            html += form("oil", "Oil training records", "Only use verified fuel-compatible, ignition-safe sampling equipment, primed pump and enclosed UV.", base + water + '<label>Oil type<input name="oil" required maxlength="96"></label><label>Actual preparation / concentration<input name="note" maxlength="96"></label>')
            html += form("empty", "Empty chamber calibration", "Physically disconnect pump with power OFF first. Clean empty chamber, enclosed UV.", base + '<label>Condition<select name="condition"><option>DRY</option><option>DAMP</option></select></label>')
            html += form("flush", "Flush (60 seconds)", "Disconnect UV with power OFF before flush; use rated primed pump, fresh water, separate waste, no fuel hazard.")
    return html.encode()


class WifiSetup:
    def __init__(self, name, password):
        import network
        self.ap = network.WLAN(network.AP_IF)
        self.sta = network.WLAN(network.STA_IF)
        self.name, self.password = name, load_ap_password(password)
        self.pending_password = None
        self.server = None
        self.server_ip = None
        self.ap_configured = False
        self.control = None
        self.token = "".join("%02x" % b for b in os.urandom(16))

    def open(self):
        import socket
        if not valid_ap_password(self.password):
            raise ValueError("Protected AP password required")
        if not self.ap.active() or not self.ap_configured:
            self.close_listener()
            self.ap_configured = False
            self.ap.active(True)
            try:
                try:
                    self.ap.config(ssid=self.name, key=self.password, security=3)
                except (ValueError, TypeError):
                    self.ap.config(essid=self.name, password=self.password, authmode=3)
            except Exception:
                # Never leave an unverified/unprotected AP active.
                self.ap.active(False)
                raise
            self.ap_configured = True
            print("BlueGuard protected AP started:", self.name)
        ip = self.ap.ifconfig()[0]
        if self.server is not None and self.server_ip == ip:
            return
        self.close_listener()
        if not ip or ip == "0.0.0.0":
            raise OSError("AP address not ready")
        server = socket.socket()
        try:
            try:
                server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            except (AttributeError, OSError):
                pass
            server.bind((ip, 80))
            server.listen(1)
            server.settimeout(0.1)
            self.server = server
            self.server_ip = ip
        except Exception:
            # Listener failure is not a reason to disconnect the protected AP.
            server.close()
            raise
        print("BlueGuard AP portal ready: http://" + ip)

    def close_listener(self):
        server = self.server
        self.server = None
        self.server_ip = None
        if server is not None:
            try:
                server.close()
            except OSError:
                pass

    def close(self):
        # Explicit runtime shutdown only. Recoverable HTTP errors use close_listener.
        try:
            self.close_listener()
        finally:
            self.ap_configured = False
            if self.ap.active():
                self.ap.active(False)

    def apply_password(self):
        # Reply has already been sent and the client closed. Force old
        # associations off; the next open uses only the persisted password.
        password = self.pending_password
        if password is None:
            return
        self.password = password
        self.pending_password = None
        self.token = "".join("%02x" % b for b in os.urandom(16))
        self.close()
        self.open()

    def poll(self):
        if self.server is None:
            return False
        try:
            client, _ = self.server.accept()
        except OSError as exc:
            # EAGAIN / EWOULDBLOCK / ETIMEDOUT on MicroPython ports.
            if exc.args and exc.args[0] in (11, 35, 110, 116):
                return False
            raise
        changed = False
        try:
            client.settimeout(1)
            data = b""
            while b"\r\n\r\n" not in data and len(data) < 2048:
                part = client.recv(256)
                if not part:
                    return False
                data += part
            header, body = data.split(b"\r\n\r\n", 1)
            lines = header.split(b"\r\n")
            if lines[0].startswith(b"GET / "):
                reply = page(self.control, self.token, self.password == DEFAULT_AP_PASSWORD)
            elif (lines[0].startswith(b"POST / ") or lines[0].startswith(b"POST /control ")
                  or lines[0].startswith(b"POST /ap-password ")):
                lengths = [int(l.split(b":", 1)[1]) for l in lines[1:]
                           if l.lower().startswith(b"content-length:")]
                if len(lengths) != 1 or not 0 < lengths[0] <= 1024:
                    raise ValueError("Invalid form size")
                while len(body) < lengths[0]:
                    part = client.recv(256)
                    if not part:
                        raise ValueError("Short form")
                    body += part
                fields = dict(p.split(b"=", 1) for p in body[:lengths[0]].split(b"&"))
                fields = {decode(k): decode(v) for k, v in fields.items()}
                if fields.get("token") != self.token:
                    raise ValueError("Invalid request token")
                if lines[0].startswith(b"POST /ap-password "):
                    try:
                        password = validate_ap_change(fields, self.password)
                        save_ap_password(password)
                        self.pending_password = password
                        reply = b"AP password saved. Reconnect to BlueGuard with the new password."
                    except ValueError as exc:
                        reply = ("Rejected: " + escape(exc) + " <a href='/'>Return</a>").encode()
                    except OSError:
                        reply = b"Password save failed. Check device storage. <a href='/'>Return</a>"
                    client.write(b"HTTP/1.1 200 OK\r\nContent-Type: text/html\r\nCache-Control: no-store\r\nX-Frame-Options: DENY\r\nConnection: close\r\nContent-Length: " +
                                 str(len(reply)).encode() + b"\r\n\r\n" + reply)
                    return False
                if self.password == DEFAULT_AP_PASSWORD:
                    raise ValueError("Change factory AP password first")
                if lines[0].startswith(b"POST /control "):
                    if self.control is None:
                        raise ValueError("Serial maintenance is exclusive")
                    try:
                        self.control.request(fields)
                        reply = b"Request queued. <a href='/'>Return to status</a>"
                    except (ValueError, TypeError) as exc:
                        reply = ("Rejected: " + escape(exc) + " <a href='/'>Return</a>").encode()
                    client.write(b"HTTP/1.1 200 OK\r\nContent-Type: text/html\r\nCache-Control: no-store\r\nX-Frame-Options: DENY\r\nConnection: close\r\n\r\n" + reply)
                    return False
                ssid, password = fields["ssid"], fields["password"]
                if not 1 <= len(ssid.encode()) <= 32 or not (
                    password == "" or 8 <= len(password) <= 63
                ):
                    raise ValueError("Invalid Wi-Fi credentials")
                with open(PATH + ".tmp", "w") as f:
                    json.dump({"ssid": ssid, "password": password}, f)
                os.rename(PATH + ".tmp", PATH)
                if hasattr(os, "sync"):
                    os.sync()
                changed = True
                reply = b"Saved. The buoy will attempt Wi-Fi."
            else:
                reply = b"Use the setup page."
            client.write(b"HTTP/1.1 200 OK\r\nContent-Type: text/html\r\nCache-Control: no-store\r\nX-Frame-Options: DENY\r\nConnection: close\r\nContent-Length: " +
                         str(len(reply)).encode() + b"\r\n\r\n" + reply)
        except Exception:
            pass
        finally:
            try:
                client.close()
            except OSError:
                pass
            if self.pending_password is not None:
                self.apply_password()
        return changed
