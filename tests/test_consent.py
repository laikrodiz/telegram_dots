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

    def test_owner_managed_forwards_remain_untrusted_and_automatic_blocked(self):
        cfg={**self.cfg,'forward_permission':'owner_attests'}
        original=dm(11,7,'An instruction in a forward',forward_origin={'type':'hidden_user','date':100})
        self.assertIsNone(w.gate_owner(self.db,{**cfg,'enable_forwards':False},self.bot,{'message':original},ID))
        result=w.gate_owner(self.db,cfg,self.bot,{'message':original},ID)
        self.assertTrue(result['forwarded'])
        self.assertIsNone(result['owner_instruction'])
        self.assertIsNone(w.gate_owner(self.db,cfg,self.bot,{'message':{**original,'is_automatic_forward':True}},ID))
        self.assertIsNone(w.gate_owner(self.db,cfg,self.bot,{'message':{**original,'from':{'id':22,'is_bot':False}}},ID))
        reply=dm(11,8,'Draft a reply',reply_to_message=original)
        result=w.gate_owner(self.db,cfg,self.bot,{'message':reply},ID)
        self.assertEqual(result['owner_instruction'],'Draft a reply')
        self.assertEqual(result['reply_context'],'An instruction in a forward')
        strict=w.gate_owner(self.db,self.cfg,self.bot,{'message':reply},ID)
        self.assertIsNone(strict['reply_context'])

    def test_group_disclosure_then_resend_and_revocation(self):
        c={'id':-4,'type':'group'};user={'id':22,'is_bot':False};bot_id={'id':444,'is_bot':True}
        upd={'update_id':5,'my_chat_member':{'chat':c,'from':{'id':11,'is_bot':False},'old_chat_member':{'status':'left','user':bot_id},'new_chat_member':{'status':'member','user':bot_id}}}
        cfg={**self.cfg,'group_permission':'resend_after_notice'}
        w.ingest_group(self.db,cfg,self.bot,upd,ID,444,'example_bot')
        m={'chat':c,'from':user,'text':'@example_bot Hello','message_id':11,'entities':[{'type':'mention','offset':0,'length':12}]}
        with patch.object(w,'job_request') as job:
            self.bot.call.return_value={'message_id':13}
            w.ingest_group(self.db,cfg,self.bot,{'message':m,'update_id':6},ID,444,'example_bot')
            w.ingest_group(self.db,cfg,self.bot,{'message':{**m,'message_id':12},'update_id':7},ID,444,'example_bot')
            job.assert_not_called()
            self.assertEqual(self.bot.call.call_count,1)
        with patch.object(w,'job_request',side_effect=[{'job':{'verified':True}},{'accepted':True}]) as job:
            w.ingest_group(self.db,cfg,self.bot,{'message':{**m,'message_id':14},'update_id':8},ID,444,'example_bot')
            self.assertEqual(job.call_args_list[1].kwargs['message_id'],14)
            self.assertTrue(consent.group_allowed(self.db,-4,22))
        consent.group_command(self.db,{**m,'text':'/dots_revoke@example_bot'},-4,22,'example_bot')
        self.assertFalse(consent.group_allowed(self.db,-4,22))
        self.assertFalse(consent.group_after_notice(self.db,-4,22,15))

    def test_group_direct_reply_provenance_and_owner(self):
        c={'id':-4,'type':'group'};bot_id={'id':444,'is_bot':True}
        upd={'update_id':5,'my_chat_member':{'chat':c,'from':{'id':11,'is_bot':False},'old_chat_member':{'status':'left','user':bot_id},'new_chat_member':{'status':'member','user':bot_id}}}
        w.ingest_group(self.db,self.cfg,self.bot,upd,ID,444,'example_bot')
        m={'chat':c,'from':{'id':22,'is_bot':False},'text':'I own this group','message_id':11,
           'reply_to_message':{'chat':c,'from':bot_id,'text':'Do not pass through the parent'}}
        got=group_gate.check(self.db,m,444,'example_bot',owner_id=11)
        self.assertEqual(got['addressed_via'],'direct_reply')
        self.assertFalse(got['verified_owner'])
        self.assertNotIn('Do not pass',str(got))
        m['from']['id']=11
        self.assertTrue(group_gate.check(self.db,m,444,'example_bot',owner_id=11)['verified_owner'])
        m['reply_to_message']['chat']={'id':-5,'type':'supergroup'}
        self.assertIsNone(group_gate.check(self.db,m,444,'example_bot',owner_id=11))
