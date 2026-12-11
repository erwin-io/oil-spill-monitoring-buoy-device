"""Password-protected local AP, small bounded HTTP form, and STA fallback."""
import json
import os

PATH = "/blueguard-wifi.json"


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


FORM = b"""<!doctype html><meta name="viewport" content="width=device-width">
<h1>BlueGuard Wi-Fi setup</h1><form method="post" action="/">
<label>Wi-Fi name <input name="ssid" required maxlength="32"></label><br>
<label>Password <input name="password" type="password" maxlength="63"></label><br>
<button>Save Wi-Fi</button></form>"""


class WifiSetup:
    def __init__(self, name, password):
        import network
        self.ap = network.WLAN(network.AP_IF)
        self.sta = network.WLAN(network.STA_IF)
        self.name, self.password = name, password
        self.server = None

    def open(self):
        import socket
        if self.server is not None or not 8 <= len(self.password) <= 63:
            return
        self.ap.active(True)
        try:
            # Newer ESP32 MicroPython uses security/key, older versions authmode/password.
            try:
                self.ap.config(ssid=self.name, key=self.password, security=3)
            except (ValueError, TypeError):
                self.ap.config(essid=self.name, password=self.password, authmode=3)
            server = socket.socket()
            try:
                try:
                    server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                except (AttributeError, OSError):
                    pass
                server.bind((self.ap.ifconfig()[0], 80))
                server.listen(1)
                server.settimeout(0.1)
                self.server = server
            except Exception:
                server.close()
                raise
        except Exception:
            self.ap.active(False)
            raise

    def close(self):
        server = self.server
        self.server = None
        try:
            if server is not None:
                server.close()
        finally:
            if self.ap.active():
                self.ap.active(False)

    def poll(self):
        if self.server is None:
            return False
        try:
            client, _ = self.server.accept()
        except OSError:
            return False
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
                reply = FORM
            elif lines[0].startswith(b"POST / "):
                lengths = [int(l.split(b":", 1)[1]) for l in lines[1:]
                           if l.lower().startswith(b"content-length:")]
                if len(lengths) != 1 or not 0 < lengths[0] <= 512:
                    raise ValueError("Invalid form size")
                while len(body) < lengths[0]:
                    part = client.recv(256)
                    if not part:
                        raise ValueError("Short form")
                    body += part
                fields = dict(p.split(b"=", 1) for p in body[:lengths[0]].split(b"&"))
                ssid, password = decode(fields[b"ssid"]), decode(fields[b"password"])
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
            client.write(b"HTTP/1.1 200 OK\r\nContent-Type: text/html\r\nConnection: close\r\nContent-Length: " +
                         str(len(reply)).encode() + b"\r\n\r\n" + reply)
        except Exception:
            pass
        finally:
            client.close()
        return changed
