"""A7670C SIM + LTE + PPP connection on the installed ESP32 UART.

UART is the modem command port until CONNECT; PPP owns it after CONNECT.
This driver never changes raw PWRKEY or touches pumps/LEDs. Serial pins are
board deployment configuration, not proof of voltage translation.
"""
from services.network import _registration, _sim_status, _attached, _signal, ppp_ready, ppp_ipv4

class CellularError(Exception):
    def __init__(self, reason, code="CELLULAR_ERROR"):
        super().__init__(reason)
        self.code=code

class ATLineTerminal:
    def __init__(self, uart, clock, poll_ms=20):
        self.uart=uart
        self.clock=clock
        self.poll_ms=poll_ms
        self.pending=b""
        self.received_bytes=0
        self.discarded_bytes=0

    def _line(self, deadline_ms, start_ms):
        while self.clock.ticks_diff(self.clock.ticks_ms(),start_ms)<deadline_ms:
            while b"\n" in self.pending:
                raw,self.pending=self.pending.split(b"\n",1)
                raw=raw.strip(b"\r ")
                if raw:
                    try:
                        return raw.decode("ascii")
                    except UnicodeError:
                        raise CellularError("Invalid modem response", "INVALID_UART_RESPONSE")
            available=self.uart.any()
            if available:
                chunk=self.uart.read(min(available,96))
                if chunk:
                    self.received_bytes+=len(chunk)
                    self.pending+=chunk.replace(b"\r", b"\n")
                    if len(self.pending)>512:
                        raise CellularError("Modem line too large", "RESPONSE_TOO_LONG")
                    continue
            self.clock.sleep_ms(self.poll_ms)
        raise CellularError("Modem response timeout", "AT_TIMEOUT")

    def command(self, command, timeout_ms=5000, terminal="OK"):
        if not isinstance(command,str) or len(command)>180 or "\r" in command or "\n" in command:
            raise ValueError("Invalid AT command")
        if terminal not in ("OK","CONNECT"):
            raise ValueError("Unsupported terminal")
        self.pending=b""
        # Discard stale input up to a fixed byte/time budget. A UART can
        # report bytes available yet return None; never spin without yielding.
        self.received_bytes=0
        self.discarded_bytes=0
        start=self.clock.ticks_ms()
        while self.uart.any():
            if self.discarded_bytes>=4096 or self.clock.ticks_diff(self.clock.ticks_ms(),start)>=500:
                raise CellularError("Modem RX buffer not drained", "RX_BACKLOG")
            block=self.uart.read(min(self.uart.any(),128,4096-self.discarded_bytes))
            if block:
                self.discarded_bytes+=len(block)
            else:
                self.clock.sleep_ms(self.poll_ms)
        payload=(command+"\r").encode()
        if self.uart.write(payload)!=len(payload):
            raise CellularError("UART write incomplete", "UART_WRITE_INCOMPLETE")
        start=self.clock.ticks_ms()
        answer=[]
        while True:
            line=self._line(timeout_ms,start)
            if line==command or not line:
                continue
            if line==terminal or (terminal=="CONNECT" and line.startswith("CONNECT ")):
                return answer
            if line=="ERROR" or (terminal=="CONNECT" and line in ("NO CARRIER","BUSY","NO DIALTONE")) or line.startswith("+CME ERROR:") or line.startswith("+CMS ERROR:"):
                code = "AT_REJECTED"
                if line in ("NO CARRIER", "BUSY", "NO DIALTONE"):
                    code = line.replace(" ", "_")
                elif line.startswith(("+CME ERROR:", "+CMS ERROR:")):
                    family, number = line.split(":", 1)
                    number = number.strip()
                    code = "CME_ERROR" if family == "+CME ERROR" else "CMS_ERROR"
                    if 1 <= len(number) <= 4 and all("0" <= c <= "9" for c in number):
                        code += "_" + number
                raise CellularError("Modem rejected AT command", code)
            if line=="OK" and terminal=="CONNECT":
                # Some modems output OK before CONNECT. Continue waiting.
                continue
            if len(answer)>=16:
                raise CellularError("Modem response exceeded bound", "RESPONSE_TOO_LONG")
            answer.append(line)

class A7670CPPP:
    """Inject uart, clock and a PPP factory (e.g. network.PPP).

    APN comes from the pre-existing local setup store. Does not invent
    configuration or modify any cloud ownership state.
    """
    def __init__(self, uart, clock, ppp_factory, configure_baud=None, probe_bauds=()):
        self.uart=uart
        self.clock=clock
        self.ppp_factory=ppp_factory
        self.configure_baud=configure_baud
        self.probe_bauds=probe_bauds
        self.baudrate=None
        self.ppp=None
        self.signal_dbm=None
        self.status="NOT_CONNECTED"
        self.sim_status=None
        self.registration=None

    def discover_command_mode(self, at, check_stop):
        """Try supported host speeds, accepting only two complete AT replies."""
        if self.configure_baud is None or not self.probe_bauds:
            self.command_mode(at)
            return
        self.status="BAUD_PROBE"
        for baud in self.probe_bauds:
            check_stop()
            self.configure_baud(baud)
            self.clock.sleep_ms(100)
            try:
                at.command("AT", timeout_ms=1500)
                at.command("AT", timeout_ms=1500)
                self.baudrate=baud
                print("LTE UART confirmed:", baud, "baud")
                print("LTE AT probe: OK")
                return
            except CellularError as exc:
                print("LTE UART probe:", baud, "baud", exc.code,
                      "rx_bytes:", at.received_bytes, "stale_bytes:", at.discarded_bytes)
        # Retain data-mode recovery at the configured speed. No modem baud
        # changes, pin guessing, power toggles, or factory resets.
        check_stop()
        self.configure_baud(self.probe_bauds[0])
        self.command_mode(at)
        check_stop()
        at.command("AT", timeout_ms=2500)
        self.baudrate=self.probe_bauds[0]
        print("LTE UART confirmed:", self.baudrate, "baud")

    def command_mode(self, at):
        """Recover an orphaned modem data session after PPP/ESP32 reset."""
        self.status="AT_PROBE"
        try:
            at.command("AT", timeout_ms=2500)
            print("LTE AT probe: OK")
            return
        except CellularError as exc:
            print("LTE AT probe:", exc.code)
        self.status="AT_ESCAPE"
        # No PPP object owns UART at this point. Guard times surround +++.
        self.clock.sleep_ms(1100)
        if self.uart.write(b"+++") != 3:
            raise CellularError("Modem escape write failed", "ESCAPE_WRITE_FAILED")
        self.clock.sleep_ms(1100)
        # Probe command mode rather than assume an escape succeeded.
        at.command("AT", timeout_ms=5000)
        print("LTE command mode recovered")
        self.status="AT_HANGUP"
        try:
            at.command("ATH", timeout_ms=5000)
        except CellularError:
            # Some modems already ended the data session; require AT again.
            at.command("AT", timeout_ms=2500)

    def connect(self, apn, register_timeout_ms=None, ppp_timeout_ms=60000,
                should_stop=None, on_progress=None):
        def check_stop():
            if should_stop is not None and should_stop():
                raise CellularError("Connection cancelled", "CANCELLED")
        def progress(state):
            self.status=state
            if on_progress is not None:
                on_progress(state)
        check_stop()
        from services.provisioning import validate_settings
        validate_settings({"label":"BlueGuard","apn":apn})
        if ppp_ready(self.ppp):
            return True
        if self.ppp is not None:
            self.disconnect()
        at=ATLineTerminal(self.uart,self.clock)
        progress("PROBING")
        self.signal_dbm=None
        self.sim_status=None
        self.registration=None
        self.discover_command_mode(at, check_stop)
        check_stop()
        progress("AT_ECHO_OFF")
        at.command("ATE0")
        check_stop()
        progress("SIM_CHECK")
        self.sim_status=_sim_status(at.command("AT+CPIN?"))
        print("LTE SIM:", self.sim_status)
        if self.sim_status!="READY":
            self.status="SIM_UNAVAILABLE"
            raise CellularError("SIM is not ready", "SIM_NOT_READY")
        progress("REGISTERING")
        start=self.clock.ticks_ms()
        while True:
            check_stop()
            registration=_registration(at.command("AT+CEREG?"))
            if registration != self.registration:
                self.registration=registration
                print("LTE registration:", registration)
            if registration in ("HOME","ROAMING"):
                break
            if registration=="DENIED":
                self.status="REGISTRATION_DENIED"
                raise CellularError("LTE registration denied", "REGISTRATION_DENIED")
            if register_timeout_ms is not None and self.clock.ticks_diff(self.clock.ticks_ms(),start)>=register_timeout_ms:
                self.status="REGISTRATION_TIMEOUT"
                raise CellularError("LTE registration timeout", "REGISTRATION_TIMEOUT")
            self.clock.sleep_ms(1500)
        check_stop()
        progress("SIGNAL_CHECK")
        self.signal_dbm=_signal(at.command("AT+CSQ"))
        print("LTE signal dBm:", self.signal_dbm)
        check_stop()
        progress("PDP_CONFIG")
        # PDP: configure only the APN value from the approved local form.
        at.command('AT+CGDCONT=1,"IP","'+apn+'"')
        # Dial *99***1#; PPP takes over the UART after CONNECT.
        check_stop()
        progress("DIALING")
        at.command("ATD*99***1#",timeout_ms=30000,terminal="CONNECT")
        progress("PPP_NEGOTIATING")
        self.ppp=self.ppp_factory(self.uart)
        # Current MicroPython PPP.connect owns activation; older ports may expose active().
        if hasattr(self.ppp, "active"):
            self.ppp.active(True)
        self.ppp.connect()
        start=self.clock.ticks_ms()
        while not ppp_ready(self.ppp):
            check_stop()
            if self.ppp.isconnected() and self.status != "PPP_IP_WAIT":
                progress("PPP_IP_WAIT")
                print("LTE PPP waiting for IPv4")
            if self.clock.ticks_diff(self.clock.ticks_ms(),start)>=ppp_timeout_ms:
                state=self.status
                self.disconnect()
                self.status=state
                raise CellularError("PPP connection timeout", "PPP_IPV4_TIMEOUT" if state=="PPP_IP_WAIT" else "PPP_TIMEOUT")
            self.clock.sleep_ms(250)
        print("LTE IPv4 assigned:", ppp_ipv4(self.ppp))
        progress("PPP_CONNECTED")
        return True

    def disconnect(self):
        if self.ppp is not None:
            try:
                self.ppp.disconnect()
            except Exception:
                pass
            try:
                if hasattr(self.ppp, "active"):
                    self.ppp.active(False)
            except Exception:
                pass
        self.ppp=None
        self.status="NOT_CONNECTED"

def open_board_cellular(clock):
    """No PWRKEY toggle: installed modem must already be correctly powered."""
    import machine
    import network
    from config import A7670C_CONFIG, A7670C_PROBE_BAUDS
    pins=A7670C_CONFIG
    tx=machine.Pin(pins["tx_pin"])
    rx=machine.Pin(pins["rx_pin"])
    uart=machine.UART(pins["uart_id"],baudrate=pins["baudrate"],
                      tx=tx,rx=rx,bits=8,parity=None,stop=1,
                      timeout=0,timeout_char=2,rxbuf=4096,flow=0)
    def configure_baud(baud):
        uart.init(baudrate=baud,tx=tx,rx=rx,bits=8,parity=None,stop=1,
                  timeout=0,timeout_char=2,rxbuf=4096,flow=0)
    bauds=(pins["baudrate"],)+tuple(b for b in A7670C_PROBE_BAUDS if b!=pins["baudrate"])
    return A7670CPPP(uart,clock,network.PPP,configure_baud,bauds)
