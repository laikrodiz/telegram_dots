import sqlite3
import unittest
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'relay'))
from events import install, enqueue, dispatch, MAX_ATTEMPTS
from callback import CallbackHttpError

class EventOutbox(unittest.TestCase):
    def setUp(self):
        self.conn=sqlite3.connect(':memory:')
        install(self.conn)
        self.echo=[]
    def test_retry_uses_the_same_key_and_timestamp(self):
        enqueue(self.conn,'alpha',0)
        enqueue(self.conn,'alpha',1)
        def fail(k,t):
            self.echo.append((k,t))
            raise ConnectionError()
        self.assertEqual(dispatch(self.conn,fail,0),'pending')
        self.assertIsNone(dispatch(self.conn,fail,1))
        self.assertEqual(dispatch(self.conn,lambda k,t:self.echo.append((k,t)),2),'sent')
        self.assertEqual(self.echo,[('alpha',0),('alpha',0)])
    def test_permanent_failure_does_not_block_other_events(self):
        enqueue(self.conn,'alpha',0)
        enqueue(self.conn,'beta',1)
        def fail(k,t):
            raise CallbackHttpError(410)
        self.assertEqual(dispatch(self.conn,fail,1),'failed')
        self.assertEqual(dispatch(self.conn,lambda k,t:self.echo.append(k),1),'sent')
        self.assertEqual(self.echo,['beta'])
    def test_eight_attempt_limit(self):
        enqueue(self.conn,'alpha',0)
        def fail(k,t):
            raise OSError()
        for i in range(MAX_ATTEMPTS):
            self.assertEqual(dispatch(self.conn,fail,i*300),'failed' if i==MAX_ATTEMPTS-1 else 'pending')
        self.assertIsNone(dispatch(self.conn,fail,MAX_ATTEMPTS*300))
