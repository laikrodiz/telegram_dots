import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'relay'))
import telegram_worker as worker

class NoticeTest(unittest.TestCase):
    def test_delivery_is_paired_owner_only(self):
        nid='jn_'+'a'*48
        owner={'chat_id':471}
        bot=Mock()
        with patch.object(worker,'job_request',side_effect=[
            {'job':{'id':nid,'text':'Test','chat_id':-900}}, {'allowed':True}, {'accepted':True}
        ]) as api:
            worker.deliver_notice({},bot,owner)
        self.assertEqual(bot.call.call_args.args[1]['chat_id'],471)
        self.assertNotIn('reply_parameters',bot.call.call_args.args[1])
        self.assertEqual(api.call_args.kwargs,{'id':nid,'state':'sent'})

    def test_revocation_prevents_delivery(self):
        nid='jn_'+'b'*48
        bot=Mock()
        with patch.object(worker,'job_request',side_effect=[
            {'job':{'id':nid,'text':'Not sent'}}, {'allowed':False}, {'accepted':True}
        ]) as api:
            worker.deliver_notice({},bot,{'chat_id':471})
        bot.call.assert_not_called()
        self.assertEqual(api.call_args.kwargs,{'id':nid,'state':'cancelled'})

    def test_ambiguous_network_never_retries(self):
        nid='jn_'+'c'*48
        bot=Mock()
        bot.call.side_effect=worker.ApiError(503)
        with patch.object(worker,'job_request',side_effect=[
            {'job':{'id':nid,'text':'Single send'}}, {'allowed':True}, {'accepted':True}
        ]) as api:
            worker.deliver_notice({},bot,{'chat_id':471})
        bot.call.assert_called_once()
        self.assertEqual(api.call_args.kwargs,{'id':nid,'state':'delivery_unknown'})
