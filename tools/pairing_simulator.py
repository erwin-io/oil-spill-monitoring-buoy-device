"""Isolated CPython device simulator executing real CloudPairing and PairButton."""
import json
import os
import sys
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from drivers.physical_pair_button import PairButton
from services.cloud_pairing import CloudPairing

class Clock:
    def __init__(self):
        self.ms=0
        self.seconds=0
    def ticks_ms(self):return self.ms
    def ticks_diff(self,now,before):return now-before
    def advance(self,ms):
        self.ms+=ms
        self.seconds+=ms//1000
    def utc(self):
        import time
        # Match the virtual API clock's 2026-11-30 00:00 UTC origin.
        return time.gmtime(1795996800+self.seconds)

class Pin:
    def __init__(self):self.level=1
    def value(self):return self.level

class Transport:
    def __init__(self,base):self.base=base
    def request(self,method,path,headers,payload):
        req=urllib.request.Request(self.base+path,data=json.dumps(payload).encode(),
                                   headers=headers,method=method)
        try:
            with urllib.request.urlopen(req,timeout=4) as response:
                return {'status':response.status,'body':json.load(response)}
        except urllib.error.HTTPError as error:
            return {'status':error.code,'body':json.load(error)}

clock=Clock()
pair=CloudPairing(os.environ['BG_LOCAL_DEVICE_ID'],os.environ['BG_LOCAL_DEVICE_KEY'],
                  Transport(os.environ['BG_LOCAL_API']),clock,utc_now=clock.utc)
pins={'reset':Pin(),'pair':Pin()}
buttons={name:PairButton(pin,clock) for name,pin in pins.items()}

class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args):pass
    def do_GET(self):
        if self.path!='/health':return self.reply(404,{})
        self.reply(200,pair.snapshot())
    def do_POST(self):
        if self.path not in ('/button/reset','/button/pair','/advance'):
            return self.reply(404,{})
        length=int(self.headers.get('content-length','0'))
        data=json.loads(self.rfile.read(length) or b'{}')
        if self.path=='/advance':
            ms=data.get('ms')
            if type(ms)!=int or not 0<=ms<=600000:return self.reply(400,{})
            clock.advance(ms);pair.tick()
        else:
            name=self.path.rsplit('/',1)[1]
            pin=pins[name];button=buttons[name]
            pin.level=0;button.poll();clock.advance(70)
            if button.poll():
                if name=='reset':pair.physically_reset()
                else:pair.physically_pressed()
            pin.level=1;button.poll();clock.advance(70);button.poll()
            pair.tick()
        self.reply(200,pair.snapshot())
    def reply(self,code,value):
        body=json.dumps(value).encode()
        self.send_response(code)
        self.send_header('Content-Type','application/json')
        self.send_header('Content-Length',str(len(body)))
        self.end_headers();self.wfile.write(body)

if __name__=='__main__':
    HTTPServer(('127.0.0.1',int(os.environ['BG_LOCAL_SIM_PORT'])),Handler).serve_forever()
