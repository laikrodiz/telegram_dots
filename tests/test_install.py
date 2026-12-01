import contextlib
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'relay'))
import setup as wizard

class Installer(unittest.TestCase):
    def test_fresh_pairing_and_safe_upgrade_guard(self):
        with tempfile.TemporaryDirectory() as d:
            base=Path(d)/'state'
            inputs=['example_bot','y','y','I AGREE','private.example.chatgpt.site','callback.example.invalid']
            fixture=[{'update_id':10,'message':{'chat':{'id':22,'type':'private'},'from':{'id':22,'is_bot':False},'text':'/pair fixture'}}]
            with (patch.dict(os.environ,{'BRIDGE_STATE_DIR':str(base)}),
                  patch.object(wizard,'Bot') as Bot,patch.object(wizard,'job_request',return_value={'job':None}),
                  patch.object(wizard,'getpass',side_effect=['fixture-secret','fixture-bearer','4'*64]),
                  patch.object(wizard.secrets,'token_urlsafe',return_value='fixture'),
                  patch('builtins.input',side_effect=inputs),contextlib.redirect_stdout(io.StringIO()) as out):
                Bot.return_value.call.return_value=fixture
                wizard.configure()
                self.assertNotIn('fixture-secret',out.getvalue())
                self.assertNotIn('fixture-bearer',out.getvalue())
                config=json.loads((base/'relay-private.json').read_text())
                self.assertEqual(config['forward_permission'],'owner_attests')
                self.assertEqual(config['group_permission'],'resend_after_notice')
                self.assertEqual(json.loads((base/'owner-private.json').read_text())['offset'],11)
                self.assertTrue(all(f.stat().st_mode&0o777==0o600 for f in base.iterdir()))
                with self.assertRaises(RuntimeError):wizard.configure()
