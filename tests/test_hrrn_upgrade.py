import unittest
from collections import deque
from chatbox.scheduling.hrrn import ServiceEstimates
from chatbox.scheduling.models import Request
from chatbox.scheduling.policies import choose_client
from chatbox.scheduling.scheduler import RequestScheduler

class HRRNUpgradeTests(unittest.TestCase):
    def test_estimation(self):
        e=ServiceEstimates(alpha=.2,initial=.01)
        p={'type':'CHAT'}; e.observe(p,.03)
        self.assertAlmostEqual(e.predict(p),.014)
        self.assertAlmostEqual(e.predict({'type':'LOGIN'}),.01)
        for i in range(100): e.observe({'type':str(i)},.01)
        self.assertEqual(set(e.values),{'CHAT','OTHER'})
    def test_ranking_and_head_only(self):
        e=ServiceEstimates(alpha=1,initial=.01)
        slow={'type':'HISTORY'}; fast={'type':'CHAT'}
        e.observe(slow,.1); e.observe(fast,.01)
        q={'a':deque([Request('a',slow,3,1,0),Request('a',fast,0,2,0)]),'b':deque([Request('b',fast,2,3,.5)])}
        self.assertEqual(choose_client(deque(['a','b']),q,'hrrn',1,1,e),'b')
        self.assertEqual(choose_client(deque(['a','b']),q,'fcfs',1,1,e),'a')
        self.assertEqual(choose_client(deque(['a','b']),q,'rr',1,1,e),'a')
    def test_scheduler_lifecycle(self):
        order=[]
        s=RequestScheduler(lambda c,p:order.append((c,p)),mode='hrrn',workers=1)
        self.addCleanup(s.join); self.addCleanup(s.close)
        for i in range(5):
            s.submit('a',i); s.submit('b',i)
        s.start(); self.assertTrue(s.wait_idle())
        self.assertEqual([i for c,i in order if c=='a'],list(range(5)))
        self.assertEqual([i for c,i in order if c=='b'],list(range(5)))
        self.assertEqual(s.snapshot()['completed'],10)
