import copy
from datetime import datetime, timezone
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import blocks
import catalog
import library
import providers
from settings import Settings
from test_providers import InlineExecutor


def music_screen(**options):
    screen = copy.deepcopy(catalog.BUILTINS['music-album'])
    screen['slots'][0]['options'].update(options)
    return screen


def observation(**changes):
    data = {'state': 'ready', 'configured': True, 'connected': True,
            'last_checked': '2026-11-27T18:00:00Z', 'error': None,
            'track': {'id': '123', 'title': 'Long track title', 'artist': 'Artist',
                      'album': 'Album', 'duration_s': 222, 'release_year': '2026',
                      'genre': 'Pop', 'track_number': 4, 'url': '',
                      'artwork': {'rgb': 'ff0000' * 1024, 'accent': '#CC5500'}}}
    data.update(changes)
    return data


class MusicScreenTests(unittest.TestCase):
    def test_screen_registers_once_and_round_trips_options(self):
        screen = music_screen(show_artist=False, detail='year', text_motion='page')
        self.assertEqual(blocks.data_needs(screen), {'music'})
        clean = {key: value for key, value in screen.items() if key in library.SCREEN_KEYS}
        clean.update(id='', based_on='music-album')
        self.assertEqual(library.validate_screen(clean, preview=True)['slots'][0]['options']['detail'], 'year')
        self.assertEqual(sum(shelf['items'].count('music-album') for shelf in catalog.SHELVES), 1)

    def test_art_stays_in_left_half_and_text_clips_to_right(self):
        screen = music_screen()
        ctx = blocks.RenderContext(data={'music': observation()}, elapsed=20)
        pixels = blocks.frame(screen, ctx)
        for y in range(32):
            self.assertEqual(pixels[y * 64:y * 64 + 32], [(255, 0, 0)] * 32)
            self.assertEqual(pixels[y * 64 + 32:y * 64 + 34], [(0, 0, 0)] * 2)
        text = [layer for layer in blocks.render_screen(screen, ctx) if layer['t'] == 'text']
        self.assertTrue(all(layer['x'] == 34 and layer['w'] == 30 for layer in text))
        self.assertTrue(all(layer.get('clip') for layer in text))
        self.assertIn('3:42', [layer['s'] for layer in text])

    def test_palette_does_not_recolour_album_cover(self):
        ctx = blocks.RenderContext(data={'music': observation()})
        pixels = blocks.frame(music_screen(), ctx, palette='neon')
        self.assertEqual(pixels[0], (255, 0, 0))

    def test_artwork_controls_round_trip_and_reject_invalid_values(self):
        screen = music_screen(artwork_look='clean', artwork_brightness=75)
        clean = {key: value for key, value in screen.items() if key in library.SCREEN_KEYS}
        clean.update(id='', based_on='music-album')
        options = library.validate_screen(clean, preview=True)['slots'][0]['options']
        self.assertEqual(options['artwork_look'], 'clean')
        self.assertEqual(options['artwork_brightness'], 75)
        for changes in ({'artwork_look': 'unknown'}, {'artwork_brightness': 24},
                        {'artwork_brightness': 101}, {'artwork_brightness': True}):
            with self.subTest(changes=changes):
                with self.assertRaises(ValueError):
                    library.validate_options('music', changes)

    def test_original_artwork_preserves_every_colour_and_exact_black(self):
        source = observation()
        colours = [(v, 255 - v, v // 2) for v in range(256)]
        colours[0] = (0, 0, 0)
        source['track']['artwork']['rgb'] = bytes(c for rgb in colours * 4 for c in rgb).hex()
        ctx = blocks.RenderContext(data={'music': source})
        for screen in (music_screen(), music_screen(artwork_look='original', artwork_brightness=100)):
            frame = blocks.frame(screen, ctx)
            self.assertEqual([frame[y * 64 + x] for y in range(32) for x in range(32)], colours * 4)

    def test_clean_blacks_switches_near_black_off_but_keeps_saturated_colours(self):
        source = observation()
        # First two pixels are at/below the cutoff; pure colours must survive.
        samples = [(0, 0, 0), (8, 4, 8), (255, 0, 0), (0, 0, 255), (255, 128, 0)]
        rgb = bytes(c for pixel in samples for c in pixel).hex() + '000000' * (1024 - len(samples))
        source['track']['artwork']['rgb'] = rgb
        ctx = blocks.RenderContext(data={'music': source})
        frame = blocks.frame(music_screen(artwork_look='clean'), ctx)
        self.assertEqual(frame[:5], [(0, 0, 0), (0, 0, 0), (255, 0, 0), (0, 0, 255), (255, 128, 0)])
        self.assertEqual(source['track']['artwork']['rgb'], rgb)

    def test_deep_contrast_darkens_shadows_more_than_clean_blacks(self):
        source = observation()
        source['track']['artwork']['rgb'] = '101010202020808080ffffff' + '000000' * 1020
        ctx = blocks.RenderContext(data={'music': source})
        clean = blocks.frame(music_screen(artwork_look='clean'), ctx)
        deep = blocks.frame(music_screen(artwork_look='deep'), ctx)
        self.assertEqual(deep[0], (0, 0, 0))
        for i in (1, 2):
            self.assertTrue(0 < deep[i][0] < clean[i][0])
            self.assertEqual(deep[i][0], deep[i][1])
            self.assertEqual(deep[i][1], deep[i][2])
        self.assertEqual(deep[3], (255, 255, 255))

    def test_artwork_brightness_dims_only_art_and_does_not_compound(self):
        source = observation()
        source['track']['artwork']['rgb'] = 'c86432' * 1024
        ctx = blocks.RenderContext(data={'music': source})
        original = blocks.frame(music_screen(), ctx)
        for _ in range(2):
            dimmed = blocks.frame(music_screen(artwork_brightness=50), ctx)
            self.assertEqual(dimmed[0], (100, 50, 25))
            self.assertEqual([dimmed[y * 64 + x] for y in range(32) for x in range(32, 64)],
                             [original[y * 64 + x] for y in range(32) for x in range(32, 64)])
        self.assertEqual(blocks.frame(music_screen(), ctx), original)

    def test_artwork_shadow_ramp_stays_monotonic_and_bounded(self):
        source = observation()
        source['track']['artwork']['rgb'] = bytes(c for v in range(256) for c in (v, v, v)).hex() * 4
        ctx = blocks.RenderContext(data={'music': source})
        for look in ('clean', 'deep'):
            frame = blocks.frame(music_screen(artwork_look=look), ctx)
            values = [frame[y * 64 + x][0] for y in range(8) for x in range(32)]
            self.assertEqual(values, sorted(values))
            self.assertEqual((values[0], values[-1]), (0, 255))

    def test_explicit_white_text_works_with_a_selected_screen_palette(self):
        ctx = blocks.RenderContext(data={'music': observation()})
        screen = music_screen(text_color='white')
        screen['style']['palette'] = 'neon'
        title = next(layer for layer in blocks.render_screen(screen, ctx)
                     if layer.get('s') == 'LONG TRACK TITLE')
        self.assertEqual(title.get('c'), '#FFFFFF')

    def test_missing_connection_never_draws_a_sample_track(self):
        for state in ('not_configured', 'not_connected', 'empty', 'reconnect', 'error'):
            with self.subTest(state=state):
                ctx = blocks.RenderContext(data={'music': {'state': state, 'track': None}})
                text = str(blocks.render_screen(music_screen(), ctx))
                self.assertNotIn('Long track title', text)
                self.assertNotIn('NOW PLAYING', text)
                self.assertNotIn('null', text)
                self.assertTrue(any(any(p) for p in blocks.frame(music_screen(), ctx)))

    def test_stale_track_is_explicit_and_options_hide_details(self):
        ctx = blocks.RenderContext(data={'music': observation(error='offline', state='error')})
        layers = blocks.render_screen(music_screen(show_artist=False, show_album=False, detail='off'), ctx)
        text = [layer['s'] for layer in layers if layer['t'] == 'text']
        self.assertNotIn('Artist', text)
        self.assertNotIn('Album', text)
        self.assertIn('STALE', text)

    def test_scroll_rows_stagger_and_new_observation_starts_at_the_beginning(self):
        source = observation()
        ctx = blocks.RenderContext(now=datetime(2026, 11, 29, tzinfo=timezone.utc),
                                   data={'music': source}, elapsed=100)
        source['track']['observed_at'] = ctx.now.isoformat()
        layers = blocks.render_screen(music_screen(), ctx)
        text = [layer for layer in layers if layer['t'] == 'text']
        self.assertTrue(all(layer.get('_elapsed') == 0 for layer in text))
        ctx.elapsed = 5
        ctx.now = datetime(2026, 11, 29, 0, 0, 5, tzinfo=timezone.utc)
        text = [layer for layer in blocks.render_screen(music_screen(), ctx) if layer['t'] == 'text']
        self.assertGreater(text[0]['_elapsed'], text[1]['_elapsed'])
        self.assertGreater(text[1]['_elapsed'], text[2]['_elapsed'])

    def test_pinned_player_resets_music_text_after_track_change(self):
        import player
        from library import default_library
        lib = default_library()
        lib['pinned'] = {'screen_id': 'music-album', 'until': None}
        board = player.Player(lib, Settings(), now_fn=lambda: 1000)
        source = observation()
        contexts = []
        def capture(_screen, ctx, *args, **kwargs):
            contexts.append(ctx)
            return [(0, 0, 0)] * 2048
        with patch('player.blocks.frame', side_effect=capture):
            board.tick(0, {'music': source})
            board.tick(40, {'music': source})
            source['track']['id'] = 'new-track'
            board.tick(41, {'music': source})
        self.assertEqual([ctx.music_elapsed for ctx in contexts], [0, 40, 0])

    def test_incomplete_and_unicode_metadata_never_raises(self):
        data = observation()
        data['track'] = {'title': 'Beyoncé — 世界', 'artwork': {'rgb': 'bad'}}
        ctx = blocks.RenderContext(data={'music': data})
        self.assertEqual(len(blocks.frame(music_screen(), ctx)), 2048)
        blocks.render_screen(music_screen(), ctx, strict=True)

    def test_provider_schedules_off_thread_and_reads_current_store_after_disconnect(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Mock()
            store.poll.return_value = observation()
            store.status.return_value = observation()
            with patch('providers.music.Store', return_value=store):
                provider = providers.Providers(Settings(), state_dir=Path(tmp), executor=InlineExecutor())
                self.addCleanup(provider.close)
                provider.update({'music'})
                store.poll.assert_called_once_with()
                self.assertEqual(provider.snapshot()['music']['track']['id'], '123')
                store.status.return_value = {'state': 'not_configured', 'track': None}
                self.assertIsNone(provider.snapshot()['music']['track'])

    def test_local_music_status_does_not_hide_existing_offline_alert(self):
        store = Mock()
        store.poll.return_value = {'state': 'error', 'track': None, 'error': 'offline'}
        store.status.return_value = store.poll.return_value
        with patch('providers.music.Store', return_value=store):
            provider = providers.Providers(Settings(), executor=InlineExecutor(), now_fn=lambda: 1000,
                                           monotonic_fn=lambda: 1000)
            self.addCleanup(provider.close)
            provider._net_attempted = True
            provider._offline_since = 950
            provider.update({'music'})
            self.assertFalse(provider.snapshot()['health']['net_ok'])
            self.assertEqual(provider.snapshot()['health']['offline_s'], 50)


if __name__ == '__main__':
    unittest.main()
