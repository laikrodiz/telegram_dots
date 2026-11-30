from pathlib import Path
import sys
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'relay'))
from telegram_worker import parse_update, eligible

class OwnerOnly(unittest.TestCase):
    def test_owner_text_and_reject_groups_forwards_quotes_other_users(self):
        own={'chat_id':111,'user_id':111}
        base={'message_id':22,'date':1,'chat':{'id':111,'type':'private'},'from':{'id':111,'is_bot':False},'text':'Test'}
        self.assertTrue(eligible(parse_update({'message':base},own)))
        for replace in (
            {'forward_origin':{}},{'quote':{}},{'reply_to_message':{}},
            {'chat':{'id':-222,'type':'group'}},{'from':{'id':222}},{'from':{'id':111,'is_bot':True}},
        ):
            self.assertIsNone(parse_update({'message':{**base,**replace}},own))
