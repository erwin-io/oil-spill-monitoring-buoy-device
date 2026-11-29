import unittest
from services.cloud_pairing import CloudPairing
from drivers.physical_pair_button import PairButton

DEVICE='BG_TEST'
KEY='K'*48
INTENT='i'*43
CHALLENGE='c'*43
NONCE='n'*43
EXPIRY='2026-11-30T00:04:00.000Z'

class Clock:
    def __init__(self):self.ms=0
    def ticks_ms(self):return self.ms
    def ticks_diff(self,a,b):return a-b
    def advance(self,ms):self.ms+=ms
    def utc(self):return (2026,11,30,0,0,0)

class Transport:
    def __init__(self,replies):self.replies=list(replies);self.calls=[]
    def request(self,method,path,headers,body):
        self.calls.append((method,path,headers,body))
        return self.replies.pop(0)

class Pin:
    level=1
    def value(self):return self.level

def reset():return {'status':201,'body':{'protocol':3,'deviceId':DEVICE,'state':'RESET','expiresAt':EXPIRY}}
def challenge():return {'status':201,'body':{'protocol':3,'deviceId':DEVICE,'intentId':INTENT,
 'challengeId':CHALLENGE,'nonce':NONCE,'expiresAt':EXPIRY}}
def confirmed():return {'status':200,'body':{'protocol':3,'deviceId':DEVICE,'intentId':INTENT,
 'challengeId':CHALLENGE,'state':'CONFIRMED'}}

class PairingV3Tests(unittest.TestCase):
    def test_reset_then_pair_and_nonce_not_persisted(self):
        clock=Clock();transport=Transport([reset(),challenge(),confirmed()])
        pair=CloudPairing(DEVICE,KEY,transport,clock,utc_now=clock.utc)
        self.assertFalse(pair.physically_pressed())
        self.assertEqual(transport.calls,[])
        self.assertTrue(pair.physically_reset())
        self.assertEqual(pair.state,'RESET_READY')
        self.assertTrue(pair.physically_pressed())
        self.assertEqual(pair.tick(),'CONFIRMED')
        self.assertFalse(pair.snapshot()['activeChallenge'])
        self.assertEqual([c[1] for c in transport.calls],['/api/v1/device/pairing-reset',
            '/api/v1/device/pairing-challenges','/api/v1/device/pairing-confirmations'])
        self.assertEqual([c[3]['protocol'] for c in transport.calls],[3,3,3])

    def test_reset_window_expiration(self):
        clock=Clock();transport=Transport([reset()])
        pair=CloudPairing(DEVICE,KEY,transport,clock,utc_now=clock.utc)
        pair.physically_reset();clock.advance(240001)
        self.assertEqual(pair.tick(),'EXPIRED')
        self.assertFalse(pair.physically_pressed())
        self.assertEqual(len(transport.calls),1)

    def test_debounced_physical_input(self):
        clock=Clock();pin=Pin();button=PairButton(pin,clock)
        pin.level=0;self.assertFalse(button.poll())
        clock.advance(70);self.assertTrue(button.poll())
        self.assertFalse(button.poll())
        pin.level=1;button.poll();clock.advance(70);button.poll()
        pin.level=0;button.poll();clock.advance(70);self.assertTrue(button.poll())

if __name__=='__main__':unittest.main()
