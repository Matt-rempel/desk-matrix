import json
from unittest.mock import Mock, patch

import web_server
from test_web_server import ServerTestCase, KEY


class MusicApiTests(ServerTestCase):
    def setUp(self):
        super().setUp()
        self.store = Mock()
        self.store.status.return_value = {'state': 'not_connected', 'configured': True, 'track': None}
        self.store.configure.return_value = self.store.status.return_value
        self.store.connect.return_value = {'state': 'empty', 'track': None}
        self.store.disconnect.return_value = {'state': 'not_configured', 'track': None}
        self.store.poll.return_value = {'state': 'empty', 'track': None}
        self.store.developer_token.return_value = 'test-developer-jwt'
        self.store.diagnostics.return_value = {'enabled': True, 'records': []}
        self.store.set_logging.return_value = {'enabled': False, 'records': []}
        self.store.clear_log.return_value = {'enabled': True, 'records': []}
        self.store.probe_developer.return_value = {'enabled': True, 'records': [{'source': 'developer_test'}]}
        item = patch('web_server.music.Store', return_value=self.store)
        item.start()
        self.addCleanup(item.stop)

    def test_music_status_and_actions_require_pairing_and_same_origin(self):
        self.assertStatus(401, self.get, '/api/music', key=None)
        self.assertStatus(403, self.post, '/api/music', {'action': 'disconnect'}, origin='https://wrong.example')
        self.assertEqual(self.get_json('/api/music')['state'], 'not_connected')
        self.assertEqual(self.post('/api/music', {'action': 'authorize', 'user_token': 'secret'})['state'], 'empty')
        self.store.connect.assert_called_once_with('secret')
        self.post('/api/music', {'action': 'disconnect'})
        self.store.disconnect.assert_called_once_with()

    def test_developer_token_only_on_paired_post_and_bound_to_verified_origin(self):
        self.assertStatus(401, self.post, '/api/music', {'action': 'developer_token'}, key=None)
        self.assertNotIn('token', self.get_json('/api/music'))
        value = self.post('/api/music', {'action': 'developer_token'})
        self.assertEqual(value, {'developer_token': 'test-developer-jwt'})
        self.store.developer_token.assert_called_once_with(self.base)

    def test_configuration_has_exact_fields_and_secret_does_not_return(self):
        data = {'action': 'configure', 'team_id': 'ABCDEFGHIJ', 'key_id': '0123456789', 'private_key': 'secret-p8'}
        response = self.post('/api/music', data)
        self.store.configure.assert_called_once_with({k: v for k, v in data.items() if k != 'action'})
        self.assertNotIn('secret-p8', json.dumps(response))
        for body in ({'action': 'configure'}, {'action': 'authorize', 'user_token': 'x', 'extra': True},
                     {'action': 'oops'}, {'action': 'disconnect', 'extra': True}):
            self.assertStatus(400, self.post, '/api/music', body)

    def test_auth_page_has_narrow_sdk_policy_while_main_page_stays_self_only(self):
        _, main_headers, _ = self.get('/')
        _, auth_headers, body = self.get('/music-connect.html')
        self.assertIn("script-src 'self';", main_headers['Content-Security-Policy'])
        self.assertNotIn('js-cdn.music.apple.com', main_headers['Content-Security-Policy'])
        self.assertIn('https://js-cdn.music.apple.com', auth_headers['Content-Security-Policy'])
        self.assertNotIn('unsafe-eval', auth_headers['Content-Security-Policy'])
        self.assertNotIn('*', auth_headers['Content-Security-Policy'])
        self.assertNotIn(KEY.encode(), body)

    def test_live_preview_reads_music_store_instead_of_sample_or_old_data_json(self):
        self.data_path.write_text(json.dumps({'music': {'track': {'title': 'old'}}}))
        data = web_server.preview_data()
        self.assertEqual(data['music'], self.store.status.return_value)
        self.store.status.return_value = {'state': 'ready', 'track': {'title': 'new'}}
        self.assertEqual(web_server.preview_data()['music']['track']['title'], 'new')

    def test_diagnostics_and_controls_require_pairing_and_validate_boolean(self):
        self.assertStatus(401, self.get, '/api/music/diagnostics', key=None)
        self.assertEqual(self.get_json('/api/music/diagnostics')['records'], [])
        self.store.poll.assert_not_called()
        self.assertEqual(self.post('/api/music', {'action': 'logging', 'enabled': False})['enabled'], False)
        self.store.set_logging.assert_called_once_with(False)
        self.assertEqual(self.post('/api/music', {'action': 'clear_log'})['records'], [])
        self.assertEqual(self.post('/api/music', {'action': 'probe_developer'})['records'][0]['source'], 'developer_test')
        self.assertStatus(403, self.post, '/api/music', {'action': 'clear_log'}, origin='https://wrong.example')
        for value in ('false', 0, None):
            self.assertStatus(400, self.post, '/api/music', {'action': 'logging', 'enabled': value})
