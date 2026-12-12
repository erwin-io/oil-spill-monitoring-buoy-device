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


def password_field(label, name, attributes=""):
    # All fields use unique, static names. No password values in HTML.
    return ('<label for="' + name + '">' + label + '</label><div class="password-row">'
            '<input id="' + name + '" name="' + name + '" type="password" ' + attributes +
            '><button type="button" class="visibility" aria-controls="' + name +
            '" aria-pressed="false" onclick="togglePassword(this)">Show</button></div>')


PORTAL_SCRIPT = "<style>#notice{position:fixed;top:12px;left:12px;right:12px;max-width:620px;margin:auto;padding:14px;background:#e5f3e8;color:#173e25;border:1px solid #91b89b;border-radius:10px;z-index:5;box-shadow:0 3px 12px #0002;display:flex;align-items:center;gap:10px}#notice[hidden]{display:none}#notice.error{background:#fce8e6;color:#842323;border-color:#dba3a0}#notice button{width:auto;flex:none;background:transparent;color:inherit;margin:0;padding:5px}#notice-text{flex:1;overflow-wrap:anywhere}button:disabled{opacity:.55;cursor:wait}#operations pre{overflow-wrap:anywhere}</style>\n<script>\n(function(){\nvar submitting=false, refreshing=false, timer, generation=0, reconnect=false;\nfunction notify(message,ok,persistent){\n  var n=document.getElementById(\"notice\");\n  clearTimeout(timer);n.className=ok?\"\":\"error\";n.hidden=false;\n  document.getElementById(\"notice-text\").textContent=message;\n  if(!persistent)timer=setTimeout(function(){n.hidden=true;},ok?4500:7000);\n}\nasync function request(url,options){\n  var c=new AbortController(),t=setTimeout(function(){c.abort();},45000);\n  try{return await fetch(url,Object.assign({cache:\"no-store\",signal:c.signal},options));}\n  finally{clearTimeout(t);}\n}\nasync function refresh(){\n  if(submitting||refreshing||reconnect||document.hidden)return;\n  var old=document.getElementById(\"operations\");if(!old)return;\n  refreshing=true;var g=generation;\n  try{\n    var response=await request(\"/status\");\n    if(!response.ok)throw Error(\"Status unavailable\");\n    var doc=new DOMParser().parseFromString(await response.text(),\"text/html\");\n    var next=doc.getElementById(\"operations\");\n    if(next&&!submitting&&g===generation){\n      if(old.getAttribute(\"data-key\")!==next.getAttribute(\"data-key\"))old.replaceWith(next);\n      else{\n        var msg=old.querySelector(\"#status-message\"),src=next.querySelector(\"#status-message\");\n        if(msg&&src)msg.textContent=src.textContent;\n      }\n    }\n  }catch(e){/* Status polling never resubmits or erases the dashboard. */}\n  finally{refreshing=false;}\n}\ndocument.addEventListener(\"DOMContentLoaded\",function(){\n  document.getElementById(\"notice-close\").addEventListener(\"click\",function(){document.getElementById(\"notice\").hidden=true;clearTimeout(timer);});\n  document.addEventListener(\"click\",function(e){\n    if(e.target.id===\"refresh-status\"){e.preventDefault();if(reconnect){location.replace(\"/\");return;}refresh();}\n  });\n  document.addEventListener(\"submit\",async function(e){\n    var form=e.target;if(form.tagName!==\"FORM\")return;\n    e.preventDefault();if(submitting||reconnect){notify(reconnect?\"Reconnect to BlueGuard and reload the page first.\":\"A request is already being sent.\",false,reconnect);return;}\n    submitting=true;generation++;\n    var btn=form.querySelector('button:not([type=\"button\"])');\n    var original=btn?btn.textContent:\"\";if(btn){btn.disabled=true;btn.textContent=\"Saving...\";}\n    try{\n      var response=await request(form.getAttribute(\"action\"),{method:\"POST\",headers:{\"Content-Type\":\"application/x-www-form-urlencoded\",\"Accept\":\"application/json\"},body:new URLSearchParams(new FormData(form)).toString()});\n      var result=await response.json();\n      if(!response.ok||!result.ok){notify(result.message||\"Request rejected.\",false,false);return;}\n      reconnect=!!result.reconnect;\n      notify(result.message,true,reconnect);\n      if(form.getAttribute(\"action\")===\"/control\")form.reset();\n      else form.querySelectorAll(\".password-row\").forEach(function(row){\n        var input=row.querySelector(\"input\"),button=row.querySelector(\"button\");\n        input.value=\"\";input.type=\"password\";button.textContent=\"Show\";button.setAttribute(\"aria-pressed\",\"false\");\n      });\n    }catch(e){notify(\"No confirmation received. Check the device status before retrying; the request may have succeeded.\",false,false);}\n    finally{if(btn){btn.disabled=false;btn.textContent=original;}submitting=false;if(!reconnect)refresh();}\n  });\n  if(document.getElementById(\"notice\").getAttribute(\"data-initial\")===\"yes\"){\n    var n=document.getElementById(\"notice\");notify(document.getElementById(\"notice-text\").textContent,n.className!==\"error\",n.getAttribute(\"data-reconnect\")===\"yes\");\n    reconnect=n.getAttribute(\"data-reconnect\")===\"yes\";\n  }\n  if(location.search)history.replaceState(null,\"\",\"/\");\n  setInterval(refresh,5000);\n});\n})();\n</script>"

def notice_markup(notice=None):
    if notice is None:
        return '<div id="notice" hidden role="status"><span id="notice-text"></span><button id="notice-close" type="button" aria-label="Dismiss">Close</button></div>'
    ok, message, reconnect = notice
    return ('<div id="notice" class="' + ("" if ok else "error") +
            '" data-initial="yes" data-reconnect="' + ("yes" if reconnect else "no") +
            '" role="status"><span id="notice-text">' + escape(message) +
            '</span><button id="notice-close" type="button" aria-label="Dismiss">Close</button></div>')


def page(control, token, default_password=False, notice=None):
    # Desktop rendering helper; the device sends the individual pieces.
    return b"".join(part.encode() for part in page_parts(control, token, default_password, notice))


def page_parts(control, token, default_password=False, notice=None):
    hidden = '<input type="hidden" name="token" value="' + token + '">'
    html = '<!doctype html><meta name="viewport" content="width=device-width, initial-scale=1"><title>BlueGuard</title><style>body{font:16px sans-serif;max-width:620px;margin:24px auto;padding:12px;color:#123345}section{border:1px solid #bacbd2;border-radius:10px;padding:14px;margin:12px 0}input,select,button{box-sizing:border-box;width:100%;padding:10px;margin:5px 0}button{background:#075b78;color:white;border:0;border-radius:6px}small{display:block}pre{white-space:pre-wrap}.password-row{display:flex;align-items:center;gap:8px}.password-row input{flex:1;min-width:0}.password-row button{width:auto;flex:none;min-width:64px;background:#e5edf0;color:#123345;border:1px solid #bacbd2}button{cursor:pointer}a{color:#075b78}</style><script>function togglePassword(b){var f=document.getElementById(b.getAttribute("aria-controls"));var show=f.type==="password";f.type=show?"text":"password";b.textContent=show?"Hide":"Show";b.setAttribute("aria-pressed",show?"true":"false");}</script><h1>BlueGuard Buoy</h1><p>Device configuration</p><nav><a href="#wifi">Wi-Fi (STA)</a> | <a href="#ap">AP password</a></nav>'
    yield html
    yield PORTAL_SCRIPT
    yield notice_markup(notice)
    if default_password:
        yield '<p><small>Factory AP password in use. Anyone nearby who knows it can access device controls. Change it when convenient.</small></p>'
    yield operation_panel(control, token)
    wifi_section = ('<section id="wifi"><h2>Wi-Fi (STA)</h2><form method="post" action="/">' + hidden +
                    '<label>Wi-Fi name<input name="ssid" required maxlength="32"></label>' +
                    password_field("Wi-Fi password", "password", 'maxlength="63" autocomplete="off"') +
                    '<button>Save Wi-Fi</button></form></section>')
    yield wifi_section
    ap_section = ('<section id="ap"><h2>Access point (AP) password</h2><p>Optional: change the password used to connect directly to BlueGuard.</p>'
                  '<form method="post" action="/ap-password">' + hidden +
                  password_field("Current AP password", "current", 'required maxlength="63" autocomplete="current-password"') +
                  password_field("New AP password", "new", 'required minlength="8" maxlength="63" autocomplete="new-password"') +
                  password_field("Confirm new password", "repeat", 'required minlength="8" maxlength="63" autocomplete="new-password"') +
                  '<small>8–63 characters. You may keep your current password. A unique password is recommended.</small>'
                  '<button>Save AP password</button></form></section>')
    yield ap_section


def operation_panel(control, token):
    hidden = '<input type="hidden" name="token" value="' + token + '">'
    if control is None:
        return '<div id="operations" data-key="serial"><p>Serial maintenance session: use Thonny for operations.</p></div>'
    state = control.snapshot()
    key = "%s-%s-%s-%s" % (state["mode"], state["busy"], state["pending"], state["fault"])
    html = '<div id="operations" data-key="' + escape(key) + '"><section><h2>Mode: ' + escape(state["mode"]) + '</h2><p>' + ('Busy / queued' if state["busy"] or state["pending"] else 'Idle') + '</p><pre id="status-message">' + escape(state["message"]) + '</pre><a id="refresh-status" href="/">Refresh status</a><small>Status refreshes automatically. Do not resubmit while busy.</small></section>'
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
    return html + '</div>'


class WifiSetup:
    def __init__(self, name, password):
        print("Wi-Fi init: loading local AP settings")
        self.name, self.password = name, load_ap_password(password)
        print("Wi-Fi init: importing network")
        import network
        print("Wi-Fi init: AP interface")
        self.ap = network.WLAN(network.AP_IF)
        print("Wi-Fi init: STA interface")
        self.sta = network.WLAN(network.STA_IF)
        self.pending_password = None
        self.redirect_notice = None
        self.server = None
        self.server_ip = None
        self.ap_configured = False
        self.control = None
        self.radio_lock = None
        self.stage = "AP_INIT"
        self.token = "".join("%02x" % b for b in os.urandom(16))

    def open(self):
        import socket
        self.stage = "AP_ACTIVE_CHECK"
        if not valid_ap_password(self.password):
            raise ValueError("Protected AP password required")
        if not self.ap.active() or not self.ap_configured:
            self.close_listener()
            self.ap_configured = False
            self.stage = "AP_ACTIVATE"
            print("AP init: activating radio")
            self.ap.active(True)
            self.stage = "AP_CONFIGURE"
            print("AP init: applying protected configuration")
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
        self.stage = "AP_IP"
        ip = self.ap.ifconfig()[0]
        if self.server is not None and self.server_ip == ip:
            return
        self.close_listener()
        if not ip or ip == "0.0.0.0":
            raise OSError("AP address not ready")
        self.stage = "AP_SOCKET_CREATE"
        print("AP init: opening HTTP listener")
        server = socket.socket()
        try:
            try:
                server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            except (AttributeError, OSError):
                pass
            self.stage = "AP_SOCKET_BIND"
            server.bind((ip, 80))
            self.stage = "AP_SOCKET_LISTEN"
            server.listen(4)
            self.stage = "AP_SOCKET_TIMEOUT"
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
        lock = getattr(self, "radio_lock", None)
        if lock is None:
            self.close()
            self.open()
        else:
            with lock:
                self.close()
                self.open()

    def poll(self):
        if self.server is None:
            return False
        try:
            client, _ = self.server.accept()
        except OSError as exc:
            # EAGAIN / EWOULDBLOCK / ETIMEDOUT on MicroPython ports.
            if exc.args and exc.args[0] in (11, 35, 110, 116, "timed out", "timeout", "ETIMEDOUT", "EAGAIN"):
                return False
            raise
        changed = False
        wants_json = False
        method = None
        response_started = False
        stage = "READ_HEADER"
        try:
            client.settimeout(2)
            data = b""
            while b"\r\n\r\n" not in data and len(data) < 4096:
                part = client.recv(256)
                if not part:
                    return False
                data += part
            if b"\r\n\r\n" not in data:
                self.respond(client, 431, "text/plain", b"Request headers too large")
                return False
            header, body = data.split(b"\r\n\r\n", 1)
            if len(header) > 4096:
                self.respond(client, 431, "text/plain", b"Request headers too large")
                return False
            lines = header.split(b"\r\n")
            wants_json = any(l.lower().startswith(b"accept:") and b"application/json" in l.lower()
                             for l in lines[1:])
            request = lines[0].split(b" ")
            if len(request) != 3:
                raise ValueError("Invalid request")
            method, path = request[:2]
            if method == b"GET" and path == b"/health":
                self.respond(client, 200, "text/plain", b"BlueGuard AP HTTP OK")
                return False
            if method == b"GET" and (path == b"/" or path.startswith(b"/?")):
                stage = "SEND_DASHBOARD"
                print("AP HTTP: GET dashboard")
                notice = None
                saved_notice = getattr(self, "redirect_notice", None)
                if saved_notice is not None and path == saved_notice[0]:
                    notice = saved_notice[1]
                    self.redirect_notice = None
                response_started = True
                self.respond_page(client, notice)
                print("AP HTTP: dashboard sent")
                return False
            if method == b"GET" and path == b"/status":
                self.respond(client, 200, "text/html", operation_panel(self.control, self.token).encode())
                return False
            if method != b"POST" or path not in (b"/", b"/control", b"/ap-password"):
                self.respond(client, 404, "text/plain", b"Unknown configuration request")
                return False
            stage = "FORM"
            lengths = [int(l.split(b":", 1)[1]) for l in lines[1:]
                       if l.lower().startswith(b"content-length:")]
            if len(lengths) != 1 or not 0 < lengths[0] <= 2048:
                raise ValueError("Invalid form size")
            while len(body) < lengths[0]:
                part = client.recv(min(256, lengths[0] - len(body)))
                if not part:
                    raise ValueError("Incomplete form")
                body += part
            fields = {}
            for pair in body[:lengths[0]].split(b"&"):
                key, value = pair.split(b"=", 1)
                key = decode(key)
                if key in fields:
                    raise ValueError("Duplicate form field")
                fields[key] = decode(value)
            if fields.get("token") != self.token:
                self.result(client, wants_json, 403, "Session expired. Reload the configuration page.")
                return False
            if path == b"/ap-password":
                password = validate_ap_change(fields, self.password)
                if password == self.password:
                    message = "AP password unchanged. No reconnect needed."
                    reconnect = False
                else:
                    save_ap_password(password)
                    self.pending_password = password
                    message = "AP password saved. Reconnect to BlueGuard using the new password, then reload."
                    reconnect = True
                self.result(client, wants_json, 200, message, reconnect)
            elif path == b"/control":
                if self.control is None:
                    raise ValueError("Serial maintenance is exclusive")
                self.control.request(fields)
                self.result(client, wants_json, 202, "Request accepted. Check operation status for completion.")
            else:
                ssid, password = fields.get("ssid", ""), fields.get("password", "")
                if not 1 <= len(ssid.encode()) <= 32 or not (
                    password == "" or 8 <= len(password) <= 63
                ):
                    raise ValueError("Invalid Wi-Fi credentials")
                with open(PATH + ".tmp", "w") as f:
                    json.dump({"ssid": ssid, "password": password}, f)
                if hasattr(os, "replace"):
                    os.replace(PATH + ".tmp", PATH)
                else:
                    os.rename(PATH + ".tmp", PATH)
                if hasattr(os, "sync"):
                    os.sync()
                changed = True
                self.result(client, wants_json, 200, "Wi-Fi settings saved. The buoy will attempt to connect.")
        except (ValueError, TypeError, KeyError) as exc:
            # Only static or known validation messages; do not echo submitted credentials.
            message = str(exc)
            if not message or len(message) > 160 or any(x in message for x in ("invalid literal", "unpack", "non-hex", "Unicode", "substring")):
                message = "Invalid configuration request. Check the fields and try again."
            if not response_started:
                try:
                    if method == b"POST":
                        self.result(client, wants_json, 400, message)
                    else:
                        self.respond(client, 400, "text/plain", b"Invalid HTTP request")
                except Exception:
                    pass
        except Exception as exc:
            # Log only stage/type, never credentials or request data.
            print("AP HTTP failure:", stage, type(exc).__name__)
            if not response_started:
                try:
                    if method == b"POST":
                        self.result(client, wants_json, 500, "Request could not be confirmed. Check connection and device storage before retrying.")
                    else:
                        self.respond(client, 503, "text/plain", b"AP temporarily busy. Open /health or retry the dashboard.")
                except Exception:
                    pass
        finally:
            try:
                client.close()
            except OSError:
                pass
            if self.pending_password is not None:
                # Allow the browser to receive the reconnect notice before disconnecting.
                import time
                time.sleep(1)
                self.apply_password()
        return changed

    def respond_page(self, client, notice=None):
        # HTTP/1.0 close-delimited response avoids building a second full-size
        # HTML/UTF-8 buffer just to calculate Content-Length.
        self.write_all(client, b"HTTP/1.0 200 OK\r\nContent-Type: text/html; charset=utf-8\r\nCache-Control: no-store\r\nX-Frame-Options: DENY\r\nConnection: close\r\n\r\n")
        for part in page_parts(self.control, self.token,
                               self.password == DEFAULT_AP_PASSWORD, notice):
            for start in range(0, len(part), 768):
                self.write_all(client, part[start:start + 768].encode())

    def respond(self, client, status, content_type, body):
        reason = {200: "OK", 202: "Accepted", 400: "Bad Request",
                  403: "Forbidden", 404: "Not Found", 431: "Request Header Fields Too Large",
                  500: "Server Error", 503: "Service Unavailable"}[status]
        header = ("HTTP/1.1 %d %s\r\nContent-Type: %s; charset=utf-8\r\n"
                  "Cache-Control: no-store\r\nX-Frame-Options: DENY\r\nConnection: close\r\n"
                  "Content-Length: %d\r\n\r\n" % (status, reason, content_type, len(body)))
        self.write_all(client, header.encode() + body)

    def write_all(self, client, data):
        written = client.write(data)
        # MicroPython blocking socket.write normally writes all; handle short writes.
        if isinstance(written, int):
            while written < len(data):
                if written <= 0:
                    raise OSError("HTTP write failed")
                n = client.write(data[written:])
                if not isinstance(n, int) or n <= 0:
                    raise OSError("HTTP write failed")
                written += n

    def result(self, client, wants_json, status, message, reconnect=False):
        ok = 200 <= status < 300
        if wants_json:
            body = json.dumps({"ok": ok, "message": message, "reconnect": reconnect}).encode()
            self.respond(client, status, "application/json", body)
        else:
            # POST/Redirect/GET: old cached pages and browsers without JS never
            # leave a POST document in browser history. One bounded flash notice.
            url = b"/?notice=" + "".join("%02x" % b for b in os.urandom(8)).encode()
            self.redirect_notice = (url, (ok, message, reconnect))
            client.write(b"HTTP/1.1 303 See Other\r\nLocation: " + url +
                         b"\r\nCache-Control: no-store\r\nConnection: close\r\nContent-Length: 0\r\n\r\n")
