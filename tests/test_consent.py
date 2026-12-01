import sqlite3
import unittest
from unittest.mock import Mock,patch
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'relay'))
import consent
import group_gate
import telegram_worker as w

ID={'user_id':11,'chat_id':11}
S='4'*64
def dm(who,mid,text,**info):
    return {'chat':{'id':who,'type':'private'},'from':{'id':who,'is_bot':False},'message_id':mid,'text':text,**info}

class Privacy(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(':memory:')
        consent.install(self.db);group_gate.install(self.db);w.events.install(self.db)
        self.bot=Mock()
        self.cfg={'enable_forwards':True,'enable_groups':True,'relay_auth':S}
    def test_exact_author_and_item_consent(self):
        original={'type':'user','date':100,'sender_user':{'id':22,'is_bot':False}}
        m=dm(11,7,'An original',forward_origin=original)
        u={'message':m}
        self.assertIsNone(w.gate_owner(self.db,self.cfg,self.bot,u,ID))
        author,code=consent.forward_identity(m,S)
        self.assertEqual(author,22)
        self.assertIn('No matching',consent.author_command(self.db,dm(33,8,'/dots_allow_forward '+code)))
        self.assertIsNone(w.gate_owner(self.db,self.cfg,self.bot,u,ID,notice=False))
        self.assertIn('No matching',consent.author_command(self.db,dm(22,8,'/dots_confirm_forward '+code)))
        self.assertIn('Nothing was shared',consent.author_command(self.db,dm(22,9,'/dots_allow_forward '+code)))
        self.assertIsNone(w.gate_owner(self.db,self.cfg,self.bot,u,ID,notice=False))
        self.assertIn('Consent saved',consent.author_command(self.db,dm(22,10,'/dots_confirm_forward '+code)))
        result=w.gate_owner(self.db,self.cfg,self.bot,u,ID)
        self.assertTrue(result['forwarded'])
        self.assertIsNone(result['owner_instruction'])
        self.assertIsNone(w.gate_owner(self.db,self.cfg,self.bot,{'message':{**m,'text':'Changed'}},ID,notice=False))
        consent.author_command(self.db,dm(22,10,'/dots_revoke_forward '+code))
        self.assertIsNone(w.gate_owner(self.db,self.cfg,self.bot,u,ID,notice=False))
    def test_unknown_forward_is_rejected(self):
        m=dm(11,7,'Secret',forward_origin={'type':'hidden_user','date':100})
        self.assertIsNone(w.gate_owner(self.db,self.cfg,self.bot,{'message':m},ID))
    def test_group_join_and_scoped_consent(self):
        c={'id':-4,'type':'group'};user={'id':22,'is_bot':False};bot_id={'id':444,'is_bot':True}
        upd={'update_id':5,'my_chat_member':{'chat':c,'from':{'id':11,'is_bot':False},'old_chat_member':{'status':'left','user':bot_id},'new_chat_member':{'status':'member','user':bot_id}}}
        w.ingest_group(self.db,self.cfg,self.bot,upd,ID,444,'example_bot')
        self.assertTrue(group_gate.is_active(self.db,-4))
        m={'chat':c,'from':user,'text':'@example_bot Hello','message_id':11,'entities':[{'type':'mention','offset':0,'length':12}]}
        with patch.object(w,'job_request') as job:
            w.ingest_group(self.db,self.cfg,self.bot,{'message':m,'update_id':6},ID,444,'example_bot')
            job.assert_not_called()
        receipt=consent.group_command(self.db,{**m,'text':'/dots_consent@example_bot'},-4,22,'example_bot')
        self.assertIn('Consent saved',receipt)
        self.assertTrue(consent.group_allowed(self.db,-4,22))
        with patch.object(w,'job_request',side_effect=[{'job':{'verified':True}},{'accepted':True}]) as job:
            w.ingest_group(self.db,self.cfg,self.bot,{'message':m,'update_id':7},ID,444,'example_bot')
            self.assertEqual(job.call_args_list[1].args[1],'tg_group_enqueue')
            self.assertEqual(job.call_args_list[1].kwargs['actor_id'],22)
            self.assertEqual(self.db.execute("SELECT COUNT(*) FROM event_outbox WHERE state='pending'").fetchone()[0],1)
        self.assertFalse(consent.group_allowed(self.db,-5,22))
        self.assertFalse(consent.group_allowed(self.db,-4,23))
        consent.group_command(self.db,{**m,'text':'/dots_revoke@example_bot'},-4,22,'example_bot')
        self.assertFalse(consent.group_allowed(self.db,-4,22))
