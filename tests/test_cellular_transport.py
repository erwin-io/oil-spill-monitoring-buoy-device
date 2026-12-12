"""Offline integration for PPP, TLS, identity, and boot cloud service."""
import json
import unittest
from drivers.a7670c_ppp import ATLineTerminal,A7670CPPP,CellularError
from services.verified_https import VerifiedHttpsTransport,TransportError

class Clock:
    def __init__(self):self.ms=0
    def ticks_ms(self):return self.ms
    def ticks_diff(self,a,b):return a-b
    def sleep_ms(self,n):self.ms+=n

class UART:
    def __init__(self,replies):
        self.responses=dict(replies)
        self.buffer=bytearray()
        self.calls=[]
    def any(self):return len(self.buffer)
    def read(self,n):
        d=bytes(self.buffer[:n]);del self.buffer[:n];return d
    def write(self,raw):
        cmd=raw.decode().strip()
        self.calls.append(cmd)
        self.buffer.extend(self.responses.get(cmd,b""))
        return len(raw)

class PPP:
    def __init__(self,uart):self.uart=uart;self.up=False
    def active(self,val):pass
    def connect(self):self.up=True
    def isconnected(self):return self.up
    def ifconfig(self):return ('10.1.2.3',)*4 if self.up else ('0.0.0.0',)*4
    def disconnect(self):self.up=False

class TerminalTests(unittest.TestCase):
    def test_uart_sim_apn_registration_and_ppp(self):
        uart=UART({"AT":b"\r\nOK\r\n",
                   "ATE0":b"\r\nOK\r\n",
                   "AT+CPIN?":b"\r\n+CPIN: READY\r\nOK\r\n",
                   "AT+CEREG?":b"\r\n+CEREG: 0,1\r\nOK\r\n",
                   "AT+CSQ":b"\r\n+CSQ: 23,0\r\nOK\r\n",
                   'AT+CGDCONT=1,"IP","internet"':b"\r\nOK\r\n",
                   "ATD*99***1#":b"\r\nCONNECT 115200\r\n"})
        modem=A7670CPPP(uart,Clock(),PPP)
        self.assertTrue(modem.connect("internet"))
        self.assertEqual(modem.status,"PPP_CONNECTED")
        self.assertEqual(modem.signal_dbm,-67)
        self.assertIn('AT+CGDCONT=1,"IP","internet"',uart.calls)

    def test_modem_registration_denied(self):
        uart=UART({"AT":b"OK\r\n","ATE0":b"OK\r\n",
                   "AT+CPIN?":b"+CPIN: READY\r\nOK\r\n",
                   "AT+CEREG?":b"+CEREG: 0,3\r\nOK\r\n"})
        with self.assertRaises(CellularError):
            A7670CPPP(uart,Clock(),PPP).connect("internet")

    def test_modem_rejects_apn_injection(self):
        modem=A7670CPPP(UART({}),Clock(),PPP)
        with self.assertRaises(ValueError):
            modem.connect('internet";AT+CFUN=1')

class FakeTlsContext:
    def __init__(self):self.verify_mode=0;self.name=None;self.ca=None
    def load_verify_locations(self,cadata):self.ca=cadata
    def wrap_socket(self,sock,server_hostname=None):
        self.name=server_hostname
        return sock

class FakeTls:
    CERT_REQUIRED=2
    PROTOCOL_TLS_CLIENT=1
    def __init__(self):self.context=FakeTlsContext()
    def SSLContext(self,_):return self.context

class FakeConnection:
    def __init__(self,response):self.response=bytearray(response);self.sent=b""
    def settimeout(self,n):pass
    def connect(self,addr):pass
    def write(self,data):self.sent+=data;return len(data)
    def read(self,n):
        data=bytes(self.response[:n]);del self.response[:n];return data
    def close(self):pass

class FakeSockets:
    SOCK_STREAM=1
    def __init__(self,response):
        self.conn=FakeConnection(response)
    def getaddrinfo(self,host,port,*args):
        return [(2,1,0,"",("127.0.0.1",443))]
    def socket(self,*args):return self.conn

class TLSTests(unittest.TestCase):
    def test_rejects_missing_ca_and_insecure_origin(self):
        with self.assertRaises(TransportError):
            VerifiedHttpsTransport("api.example.com",b"",FakeSockets(b""),FakeTls())
        with self.assertRaises(TransportError):
            VerifiedHttpsTransport("http://evil",b"x"*200,FakeSockets(b""),FakeTls())

    def test_tls_verification_and_hostname_required(self):
        reply=b'HTTP/1.1 201 Created\r\nContent-Length: 21\r\n\r\n{"state":"ACCEPTED_"}'
        net=FakeSockets(reply)
        tls=FakeTls()
        transport=VerifiedHttpsTransport("api.example.com",b"x"*200,net,tls)
        response=transport.request("POST","/api/v1/device/optical-measurements",
                     {"X-Device-ID":"buoy_01"}, {"measurementId":"x"})
        self.assertEqual(response["status"],201)
        self.assertEqual(tls.context.verify_mode,tls.CERT_REQUIRED)
        self.assertEqual(tls.context.name,"api.example.com")
        self.assertIn(b'Host: api.example.com',net.conn.sent)

    def test_http_chunked_response(self):
        net=FakeSockets(b'HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n'
                        b'15\r\n{"state":"ACCEPTED_"}\r\n0\r\n\r\n')
        transport=VerifiedHttpsTransport("api.example.com",b"x"*200,net,FakeTls())
        result=transport.request("GET","/api/v1/device/optical-measurements",{},None)
        self.assertEqual(result["body"]["state"],"ACCEPTED_")

    def test_nested_api_error_code_is_preserved(self):
        response=b'{"error":{"code":"INVALID_MEASUREMENT"}}'
        wire=(b"HTTP/1.1 409 Conflict\r\nContent-Length: "+
              str(len(response)).encode()+b"\r\n\r\n"+response)
        net=FakeSockets(wire)
        transport=VerifiedHttpsTransport("api.example.com",b"x"*200,net,FakeTls())
        result=transport.request("POST","/api/v1/device/optical-measurements",{}, {})
        self.assertEqual(result["code"],"INVALID_MEASUREMENT")

    def test_rejects_redirect(self):
        net=FakeSockets(b"HTTP/1.1 302 Found\r\nContent-Length: 0\r\n\r\n")
        transport=VerifiedHttpsTransport("api.example.com",b"x"*200,net,FakeTls())
        with self.assertRaises(TransportError):
            transport.request("GET","/api/v1/device/optical-measurements",{},None)



    def test_ascii_hostname_and_header_without_isalnum_dependency(self):
        class Host(str):
            def replace(self, *args):
                raise AssertionError("Do not rely on replace/isalnum")
        class Header(str):
            def isalnum(self):
                raise AssertionError("Do not rely on isalnum")
        net=FakeSockets(b"HTTP/1.1 201 Created\r\nContent-Length: 2\r\n\r\n{}")
        transport=VerifiedHttpsTransport(Host("api.example.com"),b"x"*200,net,FakeTls())
        self.assertEqual(transport.request("POST","/api/v1/device/optical-measurements",
                                            {Header("X-Device-ID"):"buoy_01"}, {})["status"],201)
        with self.assertRaises(TransportError):
            VerifiedHttpsTransport("api.éxample.com",b"x"*200,net,FakeTls())


    def test_tls_failure_has_safe_stage_and_errno(self):
        from unittest.mock import Mock
        net=FakeSockets(b"")
        tls=FakeTls()
        tls.context.wrap_socket=Mock(side_effect=OSError(-123))
        with self.assertRaises(TransportError) as exc:
            VerifiedHttpsTransport("api.example.com",b"x"*200,net,tls).request(
                "POST","/api/v1/device/optical-measurements",{}, {})
        self.assertIn("TLS_HANDSHAKE OSError errno=-123", str(exc.exception))

class ModemRecoveryTests(unittest.TestCase):
    def test_command_mode_recovers_after_soft_reset(self):
        class DataUART(UART):
            def __init__(self):
                super().__init__({"AT":b"OK\r\n","ATH":b"OK\r\n"})
                self.data_mode=True
            def write(self, raw):
                if raw==b"+++":
                    self.calls.append("+++")
                    self.data_mode=False
                    return len(raw)
                if self.data_mode:
                    self.calls.append(raw.decode().strip())
                    return len(raw)
                return super().write(raw)
        uart=DataUART()
        clock=Clock()
        modem=A7670CPPP(uart,clock,PPP)
        modem.command_mode(ATLineTerminal(uart,clock))
        self.assertEqual(uart.calls,["AT","+++","AT","ATH"])
        self.assertGreaterEqual(clock.ms,4700)

    def test_ppp_without_active_method(self):
        class ModernPPP:
            def __init__(self,uart): self.up=False
            def connect(self): self.up=True
            def isconnected(self): return self.up
            def ifconfig(self): return ('10.1.2.3',)*4
            def disconnect(self): self.up=False
        uart=UART({"AT":b"OK\r\n","ATE0":b"OK\r\n",
                   "AT+CPIN?":b"+CPIN: READY\r\nOK\r\n",
                   "AT+CEREG?":b"+CEREG: 0,1\r\nOK\r\n",
                   "AT+CSQ":b"+CSQ: 99,99\r\nOK\r\n",
                   'AT+CGDCONT=1,"IP","internet"':b"OK\r\n",
                   "ATD*99***1#":b"CONNECT\r\n"})
        modem=A7670CPPP(uart,Clock(),ModernPPP)
        self.assertTrue(modem.connect("internet"))
        self.assertIsNone(modem.signal_dbm)
        modem.disconnect()
        self.assertIsNone(modem.ppp)

class ModemStageDiagnosticsTests(unittest.TestCase):
    def test_probe_timeout_reports_escape_stage(self):
        modem=A7670CPPP(UART({}),Clock(),PPP)
        with self.assertRaises(CellularError) as exc:
            modem.connect("internet")
        self.assertEqual(modem.status,"AT_ESCAPE")
        self.assertEqual(exc.exception.code,"AT_TIMEOUT")

    def test_sim_error_reports_stage_and_numeric_code(self):
        modem=A7670CPPP(UART({"AT":b"OK\r","ATE0":b"OK\r",
                             "AT+CPIN?":b"+CME ERROR: 10\r"}),Clock(),PPP)
        with self.assertRaises(CellularError) as exc:
            modem.connect("internet")
        self.assertEqual(modem.status,"SIM_CHECK")
        self.assertEqual(exc.exception.code,"CME_ERROR_10")

    def test_echo_rejection_distinct_from_sim(self):
        modem=A7670CPPP(UART({"AT":b"OK\r","ATE0":b"ERROR\r"}),Clock(),PPP)
        with self.assertRaises(CellularError) as exc:
            modem.connect("internet")
        self.assertEqual(modem.status,"AT_ECHO_OFF")
        self.assertEqual(exc.exception.code,"AT_REJECTED")

    def test_non_numeric_modem_error_does_not_expose_reply(self):
        terminal=ATLineTerminal(UART({"AT":b"+CME ERROR: private value\r\n"}),Clock())
        with self.assertRaises(CellularError) as exc:
            terminal.command("AT")
        self.assertEqual(exc.exception.code,"CME_ERROR")
        self.assertNotIn("private value",str(exc.exception))

class PersistentConnectivityTests(unittest.TestCase):
    def test_default_lte_and_explicit_persisted_wifi(self):
        import tempfile,os
        from services.network import load_connectivity_mode,set_connectivity_mode
        with tempfile.TemporaryDirectory() as folder:
            path=os.path.join(folder,"mode.json")
            self.assertEqual(load_connectivity_mode(path),"LTE")
            set_connectivity_mode("WIFI",path)
            self.assertEqual(load_connectivity_mode(path),"WIFI")
            with self.assertRaises(ValueError):set_connectivity_mode("AUTO",path)
            self.assertEqual(load_connectivity_mode(path),"WIFI")
            set_connectivity_mode("LTE",path)
            self.assertEqual(load_connectivity_mode(path),"LTE")

    def test_registration_waits_beyond_previous_timeout(self):
        class DelayedRegistration(UART):
            def write(self,raw):
                if raw==b"AT+CEREG?\r":
                    count=self.calls.count("AT+CEREG?")
                    self.responses["AT+CEREG?"]=b"+CEREG: 0,2\r\nOK\r\n" if count<40 else b"+CEREG: 0,1\r\nOK\r\n"
                return super().write(raw)
        uart=DelayedRegistration({"AT":b"OK\r\n","ATE0":b"OK\r\n",
                   "AT+CPIN?":b"+CPIN: READY\r\nOK\r\n",
                   "AT+CSQ":b"+CSQ: 23,0\r\nOK\r\n",
                   'AT+CGDCONT=1,"IP","internet"':b"OK\r\n",
                   "ATD*99***1#":b"CONNECT\r\n"})
        clock=Clock()
        self.assertTrue(A7670CPPP(uart,clock,PPP).connect("internet"))
        self.assertGreaterEqual(clock.ms,60000)

    def test_indefinite_registration_can_stop(self):
        uart=UART({"AT":b"OK\r\n","ATE0":b"OK\r\n",
                   "AT+CPIN?":b"+CPIN: READY\r\nOK\r\n",
                   "AT+CEREG?":b"+CEREG: 0,2\r\nOK\r\n"})
        clock=Clock()
        with self.assertRaises(CellularError) as exc:
            A7670CPPP(uart,clock,PPP).connect("internet",should_stop=lambda:clock.ms>=3000)
        self.assertEqual(exc.exception.code,"CANCELLED")

class UARTRecoveryTests(unittest.TestCase):
    def test_stale_burst_larger_than_old_limit(self):
        uart=UART({"AT":b"\r\nOK\r\n"})
        uart.buffer.extend(b"x"*1800)
        terminal=ATLineTerminal(uart,Clock())
        self.assertEqual(terminal.command("AT"),[])
        self.assertEqual(terminal.discarded_bytes,1800)

    def test_non_progressing_uart_drain_is_bounded(self):
        class StuckUART(UART):
            def any(self):return 1
            def read(self,n):return None
        clock=Clock()
        terminal=ATLineTerminal(StuckUART({}),clock)
        with self.assertRaises(CellularError) as exc:
            terminal.command("AT")
        self.assertEqual(exc.exception.code,"RX_BACKLOG")
        self.assertEqual(clock.ms,500)

    def test_baud_probe_uses_verified_speed_without_modem_reconfiguration(self):
        uart=UART({})
        rates=[]
        def configure(baud):
            rates.append(baud)
            uart.responses["AT"]=b"\r\nOK\r\n" if baud==9600 else b""
        modem=A7670CPPP(uart,Clock(),PPP,configure,(115200,9600,57600))
        modem.discover_command_mode(ATLineTerminal(uart,modem.clock),lambda:None)
        self.assertEqual(rates,[115200,9600])
        self.assertEqual(modem.baudrate,9600)
        self.assertEqual(uart.calls,["AT","AT","AT"])

    def test_baud_probe_rejects_single_spurious_ok(self):
        uart=UART({})
        rates=[]
        def configure(baud):
            rates.append(baud)
            uart.responses["AT"]=b""
        original=uart.write
        def write(raw):
            if rates[-1]==115200 and len(uart.calls)==0:
                uart.responses["AT"]=b"OK\r\n"
            elif rates[-1]==9600:
                uart.responses["AT"]=b"OK\r\n"
            else:
                uart.responses["AT"]=b""
            return original(raw)
        uart.write=write
        modem=A7670CPPP(uart,Clock(),PPP,configure,(115200,9600))
        modem.discover_command_mode(ATLineTerminal(uart,modem.clock),lambda:None)
        self.assertEqual(modem.baudrate,9600)
        self.assertEqual(rates,[115200,9600])

class PPPIPv4Tests(unittest.TestCase):
    def test_waits_for_ip_after_link_flag(self):
        clock=Clock()
        class Delayed(PPP):
            def ifconfig(self):
                return ('10.1.2.3',)*4 if clock.ms>=3000 else ('0.0.0.0',)*4
        uart=UART({"AT":b"OK\r\n","ATE0":b"OK\r\n","AT+CPIN?":b"+CPIN: READY\r\nOK\r\n","AT+CEREG?":b"+CEREG: 0,1\r\nOK\r\n","AT+CSQ":b"+CSQ: 23,0\r\nOK\r\n",'AT+CGDCONT=1,"IP","internet"':b"OK\r\n","ATD*99***1#":b"CONNECT\r\n"})
        states=[]
        self.assertTrue(A7670CPPP(uart,clock,Delayed).connect("internet",on_progress=states.append))
        self.assertGreaterEqual(clock.ms,3000)
        self.assertIn("PPP_IP_WAIT",states)
