import os
import re
import unittest
from unittest.mock import patch, MagicMock
import sys
import time
from datetime import timedelta

# Client initialization is lazy; tests mock clients at their call sites.
import main_script
import config
import function_app
from copy import deepcopy
from datetime import date, datetime, timezone
import importlib.util

class TestBicipasierosLogic(unittest.TestCase):

    def test_monthly_leaders_logic(self):
        """
        Test that:
        1. Dates are parsed correctly (YYYY-MM).
        2. Distance/Elevation totals are aggregated correctly.
        3. The current month is skipped (as per logic).
        """
        # Setup sample data
        # Athlete A: Jan ride (10km), Feb ride (5km)
        # Athlete B: Jan ride (20km)
        # Optimization: Input is now pre-aggregated monthly stats
        athlete_stats_list = [
            ('1', 'Athlete A', {
                '2024-01': {'distance': 10000, 'elevation': 100},
                '2024-02': {'distance': 5000, 'elevation': 50}
            }),
            ('2', 'Athlete B', {
                '2024-01': {'distance': 20000, 'elevation': 200}
            })
        ]

        dist_leaders, elev_leaders = main_script.compute_monthly_leaders_for_all_unique(
            athlete_stats_list, current_month='2024-03'
        )

        # Verify January Results (2024-01)
        # Athlete B (20km) > Athlete A (10km)
        self.assertIn('2024-01', dist_leaders)
        self.assertEqual(dist_leaders['2024-01']['name'], 'Athlete B')
        self.assertEqual(dist_leaders['2024-01']['distance'], 20.0) # 20000m / 1000 = 20km

        # Verify February Results (2024-02)
        # Only Athlete A has data
        self.assertIn('2024-02', dist_leaders)
        self.assertEqual(dist_leaders['2024-02']['name'], 'Athlete A')
        self.assertEqual(dist_leaders['2024-02']['distance'], 5.0) # 5000m / 1000 = 5km

    def test_monthly_leaders_use_ids_for_duplicate_names(self):
        stats = [
            ('1', 'Same Name', {'2024-01': {'distance': 20000, 'elevation': 10}}),
            ('2', 'Same Name', {
                '2024-01': {'distance': 10000, 'elevation': 20},
                '2024-02': {'distance': 30000, 'elevation': 30},
            }),
        ]

        distance, _ = main_script.compute_monthly_leaders_for_all_unique(
            stats, current_month='2024-03'
        )

        self.assertEqual(distance['2024-01']['athlete_id'], '1')
        self.assertEqual(distance['2024-02']['athlete_id'], '2')

    def test_full_refresh_is_due_without_metadata(self):
        now = main_script.datetime(2026, 8, 17, tzinfo=main_script.timezone.utc)
        self.assertTrue(main_script.full_refresh_is_due({}, now))

    def test_recent_full_refresh_is_not_due(self):
        now = main_script.datetime(2026, 8, 17, tzinfo=main_script.timezone.utc)
        cache = {
            main_script.CACHE_METADATA_KEY: {
                'last_full_refresh': (now - timedelta(days=1)).isoformat()
            }
        }
        self.assertFalse(main_script.full_refresh_is_due(cache, now))

    def test_non_object_activity_cache_rebuilds(self):
        for root in (None, [], 'invalid', 1):
            with self.subTest(root=root):
                client = MagicMock()
                client.download_blob.return_value.readall.return_value = main_script.json.dumps(root)
                with patch.object(main_script, 'activities_blob_client', client), \
                     self.assertLogs(level='WARNING'):
                    self.assertEqual(main_script.load_activities_cache(), {})

    def test_malformed_metadata_requires_refresh(self):
        now = datetime(2026, 8, 17, tzinfo=timezone.utc)
        for metadata in (None, [], 'invalid', 1, {},
                         {'last_full_refresh': []}, {'last_full_refresh': 'invalid'}):
            with self.subTest(metadata=metadata):
                self.assertTrue(main_script.full_refresh_is_due({'__metadata__': metadata}, now))

    def test_refresh_interval_boundary_and_naive_utc_compatibility(self):
        now = datetime(2026, 8, 17, tzinfo=timezone.utc)
        for age, due in ((timedelta(days=7), True),
                         (timedelta(days=7, microseconds=-1), False)):
            for naive in (True, False):
                with self.subTest(age=age, naive=naive):
                    stamp = now - age
                    if naive:
                        stamp = stamp.replace(tzinfo=None)
                    with patch.object(main_script, 'FULL_REFRESH_INTERVAL_DAYS', 7):
                        self.assertEqual(main_script.full_refresh_is_due(
                            {'__metadata__': {'last_full_refresh': stamp.isoformat()}}, now), due)

    def test_refresh_interval_must_be_positive(self):
        with patch.dict(config.os.environ, {'TEST_INTERVAL': '0'}):
            with self.assertRaises(RuntimeError):
                config.positive_integer_setting('TEST_INTERVAL', 7)

    def test_refresh_interval_must_be_an_integer(self):
        with patch.dict(config.os.environ, {'TEST_INTERVAL': 'weekly'}):
            with self.assertRaises(RuntimeError):
                config.positive_integer_setting('TEST_INTERVAL', 7)

    def test_activity_cache_download_errors_propagate(self):
        client = MagicMock()
        client.exists.return_value = True
        client.download_blob.side_effect = RuntimeError('storage unavailable')

        with patch.object(main_script, 'activities_blob_client', client):
            with self.assertRaisesRegex(RuntimeError, 'storage unavailable'):
                main_script.load_activities_cache()

    def test_invalid_activity_cache_json_triggers_rebuild(self):
        downloader = MagicMock()
        downloader.readall.return_value = b'not-json'
        client = MagicMock()
        client.exists.return_value = True
        client.download_blob.return_value = downloader

        with patch.object(main_script, 'activities_blob_client', client):
            self.assertEqual(main_script.load_activities_cache(), {})

    def test_activity_rate_limit_raises_specific_error(self):
        response = MagicMock(status_code=429)
        fake_session = MagicMock()
        fake_session.get.return_value = response

        with patch.object(main_script, 'session', fake_session):
            with self.assertRaises(main_script.StravaRateLimitError):
                main_script.get_activities('token', 0, 1)

    def test_save_tokens_does_not_replace_newer_authorization(self):
        current = {
            'athlete': {'id': 1},
            'access_token': 'reauthorized',
            'refresh_token': 'new-refresh',
        }
        refreshed = {
            'athlete': {'id': 1},
            'access_token': 'function-refresh',
            'refresh_token': 'rotated-refresh',
        }
        downloader = MagicMock()
        downloader.readall.return_value = main_script.json.dumps([current])
        downloader.properties.etag = 'etag-1'
        client = MagicMock()
        client.exists.return_value = True
        client.download_blob.return_value = downloader

        with patch.object(main_script, 'token_blob_client', client):
            main_script.save_tokens([(refreshed, 'old-refresh')])

        client.upload_blob.assert_not_called()

    def test_token_refresh_logic_not_expired(self):
        """Test that valid tokens are returned immediately without refreshing."""
        future_time = time.time() + 3600 # Expires in 1 hour
        token_data = {
            'access_token': 'valid_token_123',
            'refresh_token': 'refresh_123',
            'expires_at': future_time
        }

        # Patch refresh_access_token to ensure it's NOT called
        with patch('main_script.refresh_access_token') as mock_refresh:
            result_token = main_script.get_valid_access_token(token_data)
            
            self.assertEqual(result_token, 'valid_token_123')
            mock_refresh.assert_not_called()

    def test_token_refresh_logic_expired(self):
        """Test that expired tokens trigger a refresh call."""
        past_time = time.time() - 3600 # Expired 1 hour ago
        token_data = {
            'access_token': 'expired_token',
            'refresh_token': 'refresh_123',
            'expires_at': past_time
        }

        # Mock response from Strava API
        new_token_data = {
            'access_token': 'new_fresh_token',
            'refresh_token': 'new_refresh_token',
            'expires_at': time.time() + 3600
        }

        with patch('main_script.refresh_access_token', return_value=new_token_data) as mock_refresh:
            result_token = main_script.get_valid_access_token(token_data)
            
            # Should return the new token
            self.assertEqual(result_token, 'new_fresh_token')
            
            # Should update the dictionary in place
            self.assertEqual(token_data['access_token'], 'new_fresh_token')
            
            mock_refresh.assert_called_once_with('refresh_123')

class TestTokenValidation(unittest.TestCase):
    def setUp(self):
        self.client = self.enterContext(patch.object(main_script, 'token_blob_client'))
        self.client.exists.return_value = True
        self.token = {'athlete': {'id': 1}, 'refresh_token': 'test-old'}
        self.updated = dict(self.token, refresh_token='test-rotated')
        self.invalid = [None, 4, 'invalid', [], {}, {'athlete': None},
                        {'athlete': []}, {'athlete': {}},
                        *({'athlete': {'id': value}} for value in (None, [], {}, True, '', '  '))]

    def downloader(self, records, etag='etag-1'):
        downloader = MagicMock()
        downloader.readall.return_value = main_script.json.dumps(records)
        downloader.properties.etag = etag
        return downloader

    def test_mixed_entries_load_and_save_without_losing_records(self):
        other = {'athlete': {'id': '2'}, 'refresh_token': 'test-other'}
        self.client.download_blob.return_value = self.downloader(
            [self.token, *self.invalid, other])
        self.assertEqual(main_script.load_tokens(), [self.token, other])
        main_script.save_tokens([(self.updated, 'test-old')])
        payload = main_script.json.loads(self.client.upload_blob.call_args.args[0])
        self.assertEqual(payload, [self.updated, other, *self.invalid])
        self.assertEqual(self.client.upload_blob.call_args.kwargs['etag'], 'etag-1')
        self.assertEqual(self.client.upload_blob.call_args.kwargs['match_condition'],
                         main_script.MatchConditions.IfNotModified)

    def test_invalid_credential_roots_fail_without_writes(self):
        for root in (None, 4, 'invalid', True):
            with self.subTest(root=root):
                self.client.download_blob.return_value = self.downloader(root)
                with self.assertRaisesRegex(ValueError, 'Token blob must contain'):
                    main_script.load_tokens()
                with self.assertRaisesRegex(ValueError, 'Token blob must contain'):
                    main_script.save_tokens([(self.updated, 'test-old')])
                self.client.upload_blob.assert_not_called()

    def test_legacy_object_and_empty_array_still_load(self):
        for root, expected in ((self.token, [self.token]), ([], [])):
            with self.subTest(root=root):
                self.client.download_blob.return_value = self.downloader(root)
                self.assertEqual(main_script.load_tokens(), expected)
        self.client.download_blob.return_value = self.downloader(self.token)
        main_script.save_tokens([(self.updated, 'test-old')])
        self.assertEqual(main_script.json.loads(self.client.upload_blob.call_args.args[0]),
                         [self.updated])

    def test_duplicate_tokens_select_latest_expiry_in_either_order(self):
        older = dict(self.token, expires_at=100)
        newer = dict(self.token, expires_at=200, refresh_token='test-newer', athlete={'id': '1'})
        for records in ([older, newer], [newer, older], [newer, deepcopy(newer)]):
            with self.subTest(records=records):
                self.client.download_blob.return_value = self.downloader(records)
                self.assertEqual(main_script.load_tokens(), [newer])

    def test_duplicate_expiry_tie_retains_first_record(self):
        first = dict(self.token, expires_at=100)
        second = dict(first, refresh_token='test-second')
        self.client.download_blob.return_value = self.downloader([first, second])
        self.assertEqual(main_script.load_tokens(), [first])

    def test_conflicting_invalid_expiry_fails_without_token_writes(self):
        for expiry in (None, '100', True, float('nan'), float('inf')):
            with self.subTest(expiry=expiry):
                self.client.download_blob.return_value = self.downloader([
                    dict(self.token, expires_at=expiry), dict(self.token, expires_at=200)])
                with self.assertRaisesRegex(ValueError, 'Conflicting authorizations require finite numeric expires_at'):
                    main_script.load_tokens()
                with self.assertRaises(ValueError):
                    main_script.save_tokens([(self.updated, 'test-old')])
                self.client.upload_blob.assert_not_called()

    def test_save_refresh_uses_latest_duplicate_and_preserves_other_records(self):
        older = dict(self.token, expires_at=100)
        newer = dict(self.token, expires_at=200, refresh_token='test-newer', athlete={'id': '1'})
        rotated = dict(newer, expires_at=300, refresh_token='test-rotated')
        self.client.download_blob.return_value = self.downloader([newer, None, older])
        main_script.save_tokens([(rotated, 'test-newer')])
        self.assertEqual(main_script.json.loads(self.client.upload_blob.call_args.args[0]),
                         [rotated, None])

    def test_newer_duplicate_reauthorization_blocks_stale_refresh(self):
        older = dict(self.token, expires_at=100)
        newer = dict(self.token, expires_at=200, refresh_token='test-newer')
        self.client.download_blob.return_value = self.downloader([newer, older])
        main_script.save_tokens([(dict(older, expires_at=300), 'test-old')])
        self.client.upload_blob.assert_not_called()

    def test_cas_retry_preserves_new_authorizations_and_malformed_entries(self):
        other = {'athlete': {'id': 2}, 'refresh_token': 'test-other'}
        self.client.download_blob.side_effect = [
            self.downloader([self.token, None]),
            self.downloader([self.token, None, other, {'athlete': []}], 'etag-2'),
        ]
        self.client.upload_blob.side_effect = [main_script.ResourceModifiedError('conflict'), None]
        main_script.save_tokens([(self.updated, 'test-old')])
        payload = main_script.json.loads(self.client.upload_blob.call_args.args[0])
        self.assertEqual(payload, [self.updated, other, None, {'athlete': []}])
        self.assertEqual(self.client.upload_blob.call_count, 2)
        self.assertEqual(self.client.upload_blob.call_args.kwargs['etag'], 'etag-2')

    def test_cas_retry_does_not_overwrite_reauthorized_token(self):
        self.client.download_blob.side_effect = [
            self.downloader([self.token, None]),
            self.downloader([dict(self.token, refresh_token='test-reauthorized'), None], 'etag-2'),
        ]
        self.client.upload_blob.side_effect = main_script.ResourceModifiedError('conflict')
        main_script.save_tokens([(self.updated, 'test-old')])
        self.client.upload_blob.assert_called_once()

    # Spec 005: stores in the shapes strava-app spec 001 writes.
    def flask_written_store(self):
        reauthorized = {'athlete': {'id': 123}, 'refresh_token': 'test-web-new',
                        'expires_at': 500}
        duplicate_a = {'athlete': {'id': 2}, 'refresh_token': 'test-dup-a', 'expires_at': 100}
        duplicate_b = {'athlete': {'id': '2'}, 'refresh_token': 'test-dup-b', 'expires_at': 200}
        return reauthorized, duplicate_b, [
            None, reauthorized, {'athlete': {}}, duplicate_a, duplicate_b]

    def test_flask_written_store_loads_one_record_per_athlete(self):
        reauthorized, duplicate_b, store = self.flask_written_store()
        self.client.download_blob.return_value = self.downloader(store)
        self.assertEqual(main_script.load_tokens(), [reauthorized, duplicate_b])

    def test_flask_written_store_saves_refresh_and_keeps_web_record(self):
        reauthorized, duplicate_b, store = self.flask_written_store()
        self.client.download_blob.return_value = self.downloader(store)
        rotated = dict(duplicate_b, refresh_token='test-rotated', expires_at=300)
        main_script.save_tokens([(rotated, 'test-dup-b')])
        self.assertEqual(main_script.json.loads(self.client.upload_blob.call_args.args[0]),
                         [reauthorized, rotated, None, {'athlete': {}}])

    def test_flask_integer_reauthorization_blocks_refresh_of_string_record(self):
        reauthorized, _, store = self.flask_written_store()
        self.client.download_blob.return_value = self.downloader(store)
        stale = {'athlete': {'id': '123'}, 'refresh_token': 'test-function-rotated',
                 'expires_at': 400}
        main_script.save_tokens([(stale, 'test-web-old')])
        self.client.upload_blob.assert_not_called()


class TestBatchSafety(unittest.TestCase):
    def setUp(self):
        self.real_load_tokens = main_script.load_tokens
        self.now = datetime(2026, 8, 17, tzinfo=timezone.utc)
        self.token = {
            'athlete': {'id': 1, 'firstname': 'Test', 'lastname': 'Rider'},
            'access_token': 'test-access', 'refresh_token': 'test-refresh',
            'expires_at': 9999999999,
        }
        self.ride = {
            'id': 7, 'type': 'Ride', 'trainer': False,
            'start_date': '2026-01-15T12:00:00Z',
            'start_date_local': '2026-01-15T07:00:00Z',
            'distance': 10000, 'total_elevation_gain': 100,
        }
        self.clients = {}
        for name in ('init_clients', 'load_tokens', 'load_activities_cache',
                     'save_activities_cache', 'save_tokens', 'session', 'cache_blob_client',
                     'events_container_client'):
            self.clients[name] = self.enterContext(patch.object(main_script, name))
        # No webhook events unless a test adds some (spec 013).
        self.clients['events_container_client'].list_blobs.return_value = []
        # Run status is recorded through a mock (spec 014).
        self.record_run = self.enterContext(patch.object(function_app, 'record_run'))
        self.clients['load_tokens'].return_value = [self.token]
        self.clients['load_activities_cache'].return_value = {}
        self.clock = self.enterContext(patch.object(main_script, 'datetime', wraps=datetime))
        self.clock.now.side_effect = lambda tz: self.now.astimezone(tz)
        self.sleep = self.enterContext(patch.object(main_script.time, 'sleep'))
        # Activity-sync tests do not exercise photo refresh (spec 006 has its own).
        self.fetch_profile = self.enterContext(patch.object(
            main_script, 'fetch_athlete_profile',
            side_effect=RuntimeError('photo refresh not under test')))

    def snapshot(self):
        return main_script.json.loads(
            self.clients['cache_blob_client'].upload_blob.call_args.args[0]
        )

    def test_duplicate_authorizations_fetch_and_publish_once_in_both_modes(self):
        for full in (True, False):
            with self.subTest(full=full):
                older = dict(self.token, expires_at=100)
                newer = dict(self.token, access_token='test-selected')
                client = MagicMock()
                client.download_blob.return_value.readall.return_value = main_script.json.dumps(
                    [newer, older, deepcopy(newer)])
                cache = {} if full else {'__metadata__': {'last_full_refresh': self.now.isoformat()}}
                self.clients['load_activities_cache'].return_value = cache
                with patch.object(main_script, 'token_blob_client', client), \
                     patch.object(main_script, 'load_tokens', self.real_load_tokens), \
                     patch.object(main_script, 'get_activities', return_value=[self.ride]) as fetch:
                    main_script.batch_process()
                fetch.assert_called_once()
                self.assertEqual(fetch.call_args.args[0], 'test-selected')
                self.assertEqual(len(self.snapshot()['data']), 1)

    def test_flask_written_store_fetches_and_publishes_each_athlete_once(self):
        reauthorized = dict(self.token, access_token='test-web-access',
                            athlete={'id': 123, 'firstname': 'Web', 'lastname': 'Rider'})
        older = dict(self.token, access_token='test-older', expires_at=100)
        newer = dict(self.token, access_token='test-newer',
                     athlete=dict(self.token['athlete'], id='1'))
        store = [None, reauthorized, {'athlete': {}}, older, newer]
        for full in (True, False):
            with self.subTest(full=full):
                client = MagicMock()
                client.download_blob.return_value.readall.return_value = \
                    main_script.json.dumps(store)
                cache = {} if full else {'__metadata__': {'last_full_refresh': self.now.isoformat()}}
                self.clients['load_activities_cache'].return_value = cache
                with patch.object(main_script, 'token_blob_client', client), \
                     patch.object(main_script, 'load_tokens', self.real_load_tokens), \
                     patch.object(main_script, 'get_activities', return_value=[self.ride]) as fetch:
                    main_script.batch_process()
                self.assertEqual([call.args[0] for call in fetch.call_args_list],
                                 ['test-web-access', 'test-newer'])
                self.assertEqual(sorted(row['name'] for row in self.snapshot()['data']),
                                 ['Test Rider', 'Web Rider'])

    def test_activity_pages_reject_non_arrays_without_response_contents(self):
        for payload in (None, {}, '', 0, False, True, 1, 'private-response',
                        {'private-response': 'unexpected'}):
            with self.subTest(payload=payload):
                self.clients['session'].get.return_value = MagicMock(
                    status_code=200, json=MagicMock(return_value=payload))
                with self.assertRaises(ValueError) as raised:
                    main_script.get_activities('test-access', 0, 1)
                self.assertEqual(str(raised.exception),
                                 'Strava activity page must be a JSON array.')

    def test_malformed_activity_pages_preserve_cache_and_snapshot(self):
        for full in (True, False):
            for later_page in (True, False):
                for payload in (None, {}, '', 0, False, True, 1, 'private-response',
                                {'private-response': 'unexpected'}):
                    with self.subTest(full=full, later_page=later_page, payload=payload):
                        cache = {'1': [deepcopy(self.ride)]}
                        if not full:
                            cache['__metadata__'] = {'last_full_refresh': self.now.isoformat()}
                        original_cache = deepcopy(cache)
                        self.clients['load_activities_cache'].return_value = cache
                        pages = [[dict(self.ride, id=8)] * 200, payload] if later_page else [payload]
                        session = self.clients['session']
                        session.get.reset_mock()
                        session.get.side_effect = [MagicMock(
                            status_code=200, json=MagicMock(return_value=page)) for page in pages]
                        self.sleep.reset_mock()
                        self.clients['save_activities_cache'].reset_mock()
                        self.clients['cache_blob_client'].reset_mock()
                        with self.assertLogs(level='ERROR') as logs:
                            with self.assertRaisesRegex(RuntimeError, 'processing failed: 1'):
                                main_script.batch_process()
                        self.assertNotIn('private-response', '\n'.join(logs.output))
                        self.clients['cache_blob_client'].upload_blob.assert_not_called()
                        self.clients['save_activities_cache'].assert_not_called()
                        self.assertEqual(cache, original_cache)
                        self.assertEqual(session.get.call_count, 2 if later_page else 1)
                        if later_page:
                            self.sleep.assert_called_once_with(1)
                        else:
                            self.sleep.assert_not_called()

    def test_empty_activity_array_allows_full_reconciliation(self):
        self.clients['load_activities_cache'].return_value = {'1': [deepcopy(self.ride)]}
        self.clients['session'].get.return_value = MagicMock(
            status_code=200, json=MagicMock(return_value=[]))
        main_script.batch_process()
        saved = self.clients['save_activities_cache'].call_args.args[0]
        self.assertEqual(saved['1'], [])
        self.assertEqual(self.snapshot()['data'][0]['activities'], 0)
        self.assertEqual(self.snapshot()['monthly_leaders'], {})
        self.clients['session'].get.assert_called_once()
        self.sleep.assert_not_called()

    def test_duplicates_across_pages_in_full_and_incremental_batches(self):
        for full in (True, False):
            with self.subTest(full=full):
                cached_ride = dict(self.ride, id=6, start_date='2026-01-14T12:00:00Z',
                                   start_date_local='2026-01-14T07:00:00Z')
                cache = {'1': [cached_ride]}
                if not full:
                    cache['__metadata__'] = {'last_full_refresh': self.now.isoformat()}
                self.clients['load_activities_cache'].return_value = cache
                # An exact full page followed by overlap and repeated new IDs.
                pages = [[self.ride] * 200, [self.ride, cached_ride]]
                self.clients['session'].get.side_effect = [
                    MagicMock(status_code=200, json=MagicMock(return_value=page))
                    for page in pages
                ]
                self.sleep.reset_mock()
                main_script.batch_process()
                saved = deepcopy(self.clients['save_activities_cache'].call_args.args[0])
                self.assertEqual(sorted(a['id'] for a in saved['1']), [6, 7])
                snapshot = self.snapshot()
                self.assertEqual(snapshot['data'][0], {
                    'athlete_id': '1', 'photo_url': None,
                    'name': 'Test Rider', 'activities': 2, 'distance': 20.0,
                    'elevation': 200, 'rank': 1,
                })
                self.assertEqual(snapshot['monthly_leaders']['2026-01']['distance'], 20.0)
                self.assertEqual(snapshot['elevation_monthly_leaders']['2026-01']['elevation'], 200)
                self.sleep.assert_called_once_with(1)
                calls = self.clients['session'].get.call_args_list[-2:]
                expected_start = (int(datetime(2026, 1, 1, tzinfo=main_script.PANAMA_TZ).timestamp())
                                  if full else int(datetime(2026, 1, 14, 12, tzinfo=timezone.utc).timestamp()) - 1)
                self.assertEqual(calls[0].kwargs['params']['after'], expected_start)
                self.assertEqual(calls[1].kwargs['params']['page'], 2)
                self.clients['load_activities_cache'].return_value = saved
                self.clients['session'].get.side_effect = [
                    MagicMock(status_code=200, json=MagicMock(return_value=[self.ride, self.ride]))
                ]
                main_script.batch_process()
                self.assertEqual(self.snapshot()['data'], snapshot['data'])

    def test_full_refresh_replaces_stale_cache_and_defaults_missing_metrics(self):
        self.clients['load_activities_cache'].return_value = {'1': [dict(self.ride, id=99)]}
        ride = {key: value for key, value in self.ride.items()
                if key not in ('start_date_local', 'distance', 'total_elevation_gain')}
        self.clients['session'].get.return_value = MagicMock(
            status_code=200, json=MagicMock(return_value=[ride, ride]))
        main_script.batch_process()
        cache = self.clients['save_activities_cache'].call_args.args[0]
        self.assertEqual([a['id'] for a in cache['1']], [7])
        self.assertEqual(cache['1'][0]['start_date_local'], ride['start_date'])
        self.assertEqual(cache['__metadata__']['last_full_refresh'], self.now.isoformat())
        self.assertEqual(self.snapshot()['data'][0]['distance'], 0)

    def test_full_refresh_bypasses_corrupt_athlete_records(self):
        for old_records in (None, 42, 'invalid', {}, [None], [{}],
                            [{'start_date': None}], [{'start_date_local': '2026-01-01'}]):
            with self.subTest(old_records=old_records):
                self.clients['load_activities_cache'].return_value = {'1': old_records}
                with patch.object(main_script, 'get_activities', return_value=[self.ride]) as fetch:
                    main_script.batch_process()
                self.assertEqual(fetch.call_args.args[1], int(datetime(
                    2026, 1, 1, tzinfo=main_script.PANAMA_TZ).timestamp()))
                saved = self.clients['save_activities_cache'].call_args.args[0]
                self.assertEqual([ride['id'] for ride in saved['1']], [7])
                self.assertEqual(saved['__metadata__']['last_full_refresh'], self.now.isoformat())
                self.assertEqual(self.snapshot()['data'][0]['activities'], 1)

    def test_failed_full_rebuild_preserves_corrupt_cache_and_snapshot(self):
        for error in (RuntimeError('fetch failed'), main_script.StravaRateLimitError('rate limited')):
            with self.subTest(error=type(error).__name__):
                cache = {'1': [None]}
                self.clients['load_activities_cache'].return_value = cache
                with patch.object(main_script, 'get_activities', side_effect=error) as fetch:
                    with self.assertRaises(type(error)):
                        main_script.batch_process()
                fetch.assert_called_once()
                self.clients['save_activities_cache'].assert_not_called()
                self.clients['cache_blob_client'].upload_blob.assert_not_called()
                self.assertEqual(cache, {'1': [None]})

    def test_malformed_metadata_batch_rebuilds_and_publishes(self):
        for metadata in (None, [], 'invalid', {'last_full_refresh': []}):
            with self.subTest(metadata=metadata):
                self.clients['load_activities_cache'].return_value = {
                    '__metadata__': metadata, '1': [dict(self.ride, id=99)]}
                with patch.object(main_script, 'get_activities', return_value=[self.ride]) as fetch:
                    main_script.batch_process()
                self.assertEqual(fetch.call_args.args[1], int(datetime(
                    2026, 1, 1, tzinfo=main_script.PANAMA_TZ).timestamp()))
                cache = self.clients['save_activities_cache'].call_args.args[0]
                self.assertEqual([a['id'] for a in cache['1']], [7])
                self.assertEqual(cache['__metadata__']['last_full_refresh'], self.now.isoformat())
                self.assertEqual(self.snapshot()['data'][0]['activities'], 1)

    def test_calendar_stays_at_run_instant_across_month_and_year_boundaries(self):
        for month, day in ((8, 31), (12, 31)):
            for full in (True, False):
                with self.subTest(month=month, full=full):
                    start = datetime(2026, month, day, 23, 59, tzinfo=main_script.PANAMA_TZ)
                    self.now = start.astimezone(timezone.utc)
                    recent_ride = dict(self.ride, id=8,
                                       start_date=f'2026-{month:02d}-15T12:00:00Z',
                                       start_date_local=f'2026-{month:02d}-15T07:00:00Z')
                    cache = {'1': [deepcopy(self.ride)]}
                    if not full:
                        cache['__metadata__'] = {'last_full_refresh': self.now.isoformat()}
                    self.clients['load_activities_cache'].return_value = cache

                    def fetch_after_midnight(*args):
                        self.now = (start + timedelta(minutes=2)).astimezone(timezone.utc)
                        return [deepcopy(self.ride), recent_ride]

                    with patch.object(main_script, 'get_activities', side_effect=fetch_after_midnight) as fetch:
                        main_script.batch_process()
                    snapshot = self.snapshot()
                    self.assertEqual(snapshot['last_updated'], start.strftime('%Y-%m-%d %I:%M %p'))
                    self.assertEqual(set(snapshot['monthly_leaders']), {'2026-01'})
                    self.assertEqual(set(snapshot['elevation_monthly_leaders']), {'2026-01'})
                    self.assertEqual(snapshot['data'][0]['activities'], 2)
                    self.assertEqual(fetch.call_args.args[2], int(datetime(
                        2027, 1, 1, tzinfo=main_script.PANAMA_TZ).timestamp()))
                    expected_start = (datetime(2026, 1, 1, tzinfo=main_script.PANAMA_TZ)
                                      if full else datetime(2026, 1, 15, 11, 59, 59, tzinfo=timezone.utc))
                    self.assertEqual(fetch.call_args.args[1], int(expected_start.timestamp()))
                    if full:
                        saved = self.clients['save_activities_cache'].call_args.args[0]
                        self.assertEqual(saved['__metadata__']['last_full_refresh'],
                                         start.astimezone(timezone.utc).isoformat())

    def test_next_year_run_filters_previous_year_and_handles_empty_results(self):
        self.now = datetime(2027, 1, 1, 6, tzinfo=timezone.utc)
        self.clients['load_activities_cache'].return_value = {
            '1': [self.ride], '__metadata__': {'last_full_refresh': self.now.isoformat()}}
        with patch.object(main_script, 'get_activities', return_value=[]) as fetch:
            main_script.batch_process()
        self.assertEqual(fetch.call_args.args[1], int(datetime(
            2027, 1, 1, tzinfo=main_script.PANAMA_TZ).timestamp()))
        self.assertEqual(self.snapshot()['data'][0]['activities'], 0)
        self.assertEqual(self.snapshot()['monthly_leaders'], {})

    def test_identified_athlete_missing_credentials_aborts_publication(self):
        self.clients['load_tokens'].return_value = [{'athlete': {'id': 1}}]
        with self.assertRaisesRegex(RuntimeError, 'processing failed: 1'):
            main_script.batch_process()
        self.clients['cache_blob_client'].upload_blob.assert_not_called()

    def test_rate_limit_preserved_for_both_token_save_outcomes_and_fetch_modes(self):
        # Spec 011: a failed save now stops the athlete before any fetch, so only
        # the successful save reaches the rate limit.
        for full in (True, False):
            for fails in (False,):
                with self.subTest(full=full, save_fails=fails):
                    self.sleep.reset_mock()
                    self.clients['load_tokens'].return_value = [deepcopy(self.token)]
                    self.clients['load_activities_cache'].return_value = (
                        {} if full else {'__metadata__': {'last_full_refresh': self.now.isoformat()}})
                    save = self.clients['save_tokens']
                    save.reset_mock()
                    save.side_effect = RuntimeError('sensitive-detail') if fails else None
                    rate_limit = main_script.StravaRateLimitError('rate limited')
                    with patch.object(main_script, 'get_valid_access_token', return_value='test-rotated'), \
                         patch.object(main_script, 'get_activities', side_effect=rate_limit), \
                         patch.object(function_app, 'batch_process', wraps=main_script.batch_process) as batch, \
                         patch.object(function_app, 'polling_due', return_value=True), \
                         self.assertLogs(level='INFO') as logs:
                        with self.assertRaises(main_script.StravaRateLimitError) as raised:
                            function_app.main(MagicMock(past_due=False))
                    self.assertIs(raised.exception, rate_limit)
                    batch.assert_called_once()
                    self.sleep.assert_not_called()
                    save.assert_called_once()
                    self.assertNotIn('sensitive-detail', '\n'.join(logs.output))
                    self.clients['cache_blob_client'].upload_blob.assert_not_called()
                    self.clients['save_activities_cache'].assert_not_called()

    def test_later_refresh_rate_limit_preserves_earlier_rotated_tokens(self):
        self.clients['load_tokens'].return_value = [self.token, dict(self.token, athlete={
            'id': 2, 'firstname': 'Second', 'lastname': 'Rider'})]
        rate_limit = main_script.StravaRateLimitError('refresh rate limited')
        with patch.object(main_script, 'get_valid_access_token',
                          side_effect=['test-rotated', rate_limit]), \
             patch.object(main_script, 'get_activities', return_value=[self.ride]):
            with self.assertRaises(main_script.StravaRateLimitError) as raised:
                main_script.batch_process()
        self.assertIs(raised.exception, rate_limit)
        updates = self.clients['save_tokens'].call_args.args[0]
        self.assertEqual(len(updates), 1)
        self.assertEqual(updates[0][0]['athlete']['id'], 1)
        self.assertEqual(updates[0][1], 'test-refresh')
        self.clients['cache_blob_client'].upload_blob.assert_not_called()
        self.clients['save_activities_cache'].assert_not_called()

    def test_refresh_rate_limit_without_rotated_tokens_does_not_save(self):
        self.token['expires_at'] = 0
        self.clients['session'].post.return_value = MagicMock(status_code=429)
        with self.assertRaises(main_script.StravaRateLimitError):
            main_script.batch_process()
        self.clients['save_tokens'].assert_not_called()
        self.clients['session'].get.assert_not_called()
        self.clients['cache_blob_client'].upload_blob.assert_not_called()

    def test_athlete_failure_never_publishes_partial_snapshot(self):
        self.clients['load_tokens'].return_value = [self.token, dict(self.token, athlete={
            'id': 2, 'firstname': 'Second', 'lastname': 'Rider'})]
        with patch.object(main_script, 'get_activities', side_effect=[[self.ride], RuntimeError('failed')]):
            with self.assertRaisesRegex(RuntimeError, 'processing failed: 2'):
                main_script.batch_process()
        self.clients['cache_blob_client'].upload_blob.assert_not_called()
        self.clients['save_activities_cache'].assert_not_called()

    def test_function_exhausts_ordinary_retries(self):
        with patch.object(function_app, 'batch_process', side_effect=RuntimeError('failed')) as batch:
            with self.assertRaisesRegex(RuntimeError, 'failed'):
                function_app.main(MagicMock(past_due=False))
        self.assertEqual(batch.call_count, 3)
        self.assertEqual(self.sleep.call_count, 2)
        self.assertTrue(all(call.args == (60,) for call in self.sleep.call_args_list))

    def test_function_reports_import_failure_without_retry(self):
        spec = importlib.util.spec_from_file_location('adapter_import_test', function_app.__file__)
        adapter = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, {'main_script': None}):
            spec.loader.exec_module(adapter)
        with self.assertRaisesRegex(RuntimeError, 'import failed'):
            adapter.main(MagicMock(past_due=False))
        self.sleep.assert_not_called()


if __name__ == '__main__':
    unittest.main()


# Spec 006: publish athlete profile photos.
PHOTO = 'https://dgalywyr863hv.cloudfront.net/pictures/athletes/1/large.jpg'
NEW_PHOTO = 'https://dgalywyr863hv.cloudfront.net/pictures/athletes/1/new.jpg'


class TestPhotoUrls(unittest.TestCase):
    def test_only_https_non_default_urls_are_usable(self):
        cases = [
            (PHOTO, PHOTO),
            ('avatar/athlete/large.png', None),
            ('https://www.strava.com/avatar/athlete/large.png', None),
            ('https://d3nn82uaxijpm6.cloudfront.net/assets/avatar/athlete/medium.png', None),
            ('http://example.test/photo.jpg', None),
            ('', None), (None, None), (42, None), (['https://x.test/a.jpg'], None),
        ]
        for value, expected in cases:
            with self.subTest(value=value):
                self.assertEqual(main_script.usable_photo_url(value), expected)


class TestFetchAthleteProfile(unittest.TestCase):
    def setUp(self):
        self.session = self.enterContext(patch.object(main_script, 'session'))

    def test_requests_current_athlete_with_bounded_timeout(self):
        self.session.get.return_value = MagicMock(status_code=200, json=MagicMock(return_value={'profile': PHOTO}))
        self.assertEqual(main_script.fetch_athlete_profile('test-access'), {'profile': PHOTO})
        args, kwargs = self.session.get.call_args
        self.assertEqual(args[0], 'https://www.strava.com/api/v3/athlete')
        self.assertEqual(kwargs['headers'], {'Authorization': 'Bearer test-access'})
        self.assertEqual(kwargs['timeout'], (5, 20))

    def test_rate_limit_and_malformed_responses(self):
        self.session.get.return_value = MagicMock(status_code=429)
        with self.assertRaises(main_script.StravaRateLimitError):
            main_script.fetch_athlete_profile('test-access')
        self.session.get.return_value = MagicMock(status_code=200, json=MagicMock(return_value=['private-response']))
        with self.assertRaisesRegex(ValueError, 'must be a JSON object'):
            main_script.fetch_athlete_profile('test-access')


class TestResolvePhoto(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 8, 17, 12, tzinfo=timezone.utc)
        self.token = {'athlete': {'id': 1, 'profile': PHOTO}, 'access_token': 'test-access'}
        self.fetch = self.enterContext(patch.object(main_script, 'fetch_athlete_profile'))
        self.fetch.return_value = {'profile': NEW_PHOTO}

    def resolve(self, cache):
        return main_script.resolve_photo(self.token, '1', cache, self.now)

    def test_never_refreshed_fetches_and_caches(self):
        cache = {}
        self.assertEqual(self.resolve(cache), (NEW_PHOTO, True))
        self.fetch.assert_called_once_with('test-access')
        self.assertEqual(cache, {'1': {'url': NEW_PHOTO, 'refreshed_at': self.now.isoformat()}})

    def test_recent_refresh_makes_no_request(self):
        for url in (NEW_PHOTO, None):
            with self.subTest(url=url):
                cache = {'1': {'url': url, 'refreshed_at': (self.now - timedelta(hours=23)).isoformat()}}
                self.assertEqual(self.resolve(cache), (url, False))
                self.fetch.assert_not_called()

    def test_refresh_is_due_after_a_day_or_with_bad_metadata(self):
        for refreshed_at in ((self.now - timedelta(hours=24)).isoformat(), 'yesterday', None, '2026-08-16T11:00:00'):
            with self.subTest(refreshed_at=refreshed_at):
                self.fetch.reset_mock()
                cache = {'1': {'url': PHOTO, 'refreshed_at': refreshed_at}}
                self.assertEqual(self.resolve(cache), (NEW_PHOTO, True))
                self.fetch.assert_called_once()

    def test_placeholder_response_caches_no_photo(self):
        self.fetch.return_value = {'profile': 'avatar/athlete/large.png'}
        cache = {}
        self.assertEqual(self.resolve(cache), (None, True))
        self.assertIsNone(cache['1']['url'])

    def test_failure_keeps_last_known_photo_without_caching(self):
        self.fetch.side_effect = ValueError('private-response')
        cases = [({}, PHOTO),
                 ({'1': {'url': NEW_PHOTO, 'refreshed_at': '2026-08-01T00:00:00+00:00'}}, NEW_PHOTO),
                 ({'1': {'url': None, 'refreshed_at': '2026-08-01T00:00:00+00:00'}}, None)]
        for cache, expected in cases:
            with self.subTest(cache=cache):
                before = deepcopy(cache)
                with self.assertLogs(level='WARNING') as logs:
                    self.assertEqual(self.resolve(cache), (expected, False))
                self.assertEqual(cache, before)
                self.assertNotIn('private-response', '\n'.join(logs.output))

    def test_rate_limit_propagates(self):
        self.fetch.side_effect = main_script.StravaRateLimitError('limit')
        with self.assertRaises(main_script.StravaRateLimitError):
            self.resolve({})


class TestPublishedPhotos(unittest.TestCase):
    setUp = TestBatchSafety.setUp
    snapshot = TestBatchSafety.snapshot

    def athlete(self, athlete_id, photo, name=('Test', 'Rider')):
        return dict(self.token, athlete={'id': athlete_id, 'firstname': name[0],
                                         'lastname': name[1], 'profile': photo})

    def run_batch(self, tokens, cache=None, activities=None):
        self.clients['load_tokens'].return_value = tokens
        self.clients['load_activities_cache'].return_value = cache if cache is not None else {}
        rides = activities or [self.ride]
        with patch.object(main_script, 'get_activities', return_value=rides):
            main_script.batch_process()
        return self.snapshot()

    def test_rows_and_winners_carry_photos_by_athlete_id(self):
        second = dict(self.ride, id=9, distance=5000, total_elevation_gain=500)
        tokens = [self.athlete(1, PHOTO), self.athlete(2, 'avatar/athlete/large.png')]
        with patch.object(main_script, 'get_activities', side_effect=[[self.ride], [second]]):
            self.clients['load_tokens'].return_value = tokens
            self.clients['load_activities_cache'].return_value = {}
            main_script.batch_process()
        snapshot = self.snapshot()
        rows = {row['athlete_id']: row for row in snapshot['data']}
        self.assertEqual(rows['1']['photo_url'], PHOTO)
        self.assertIsNone(rows['2']['photo_url'])
        self.assertEqual(rows['1']['name'], rows['2']['name'])  # duplicate display names
        self.assertEqual(snapshot['monthly_leaders']['2026-01'],
                         {'athlete_id': '1', 'name': 'Test Rider', 'distance': 10.0, 'photo_url': PHOTO})
        self.assertEqual(snapshot['elevation_monthly_leaders']['2026-01'],
                         {'athlete_id': '2', 'name': 'Test Rider', 'elevation': 500, 'photo_url': None})

    def test_winnerless_months_keep_their_shape(self):
        leaders, _ = main_script.compute_monthly_leaders_for_all_unique(
            [('1', 'A', {'2026-01': {'distance': 1, 'elevation': 1},
                         '2026-02': {'distance': 1, 'elevation': 1}})], current_month='2026-08')
        self.assertEqual(leaders['2026-02'], {'name': None, 'distance': 0})
        snapshot = self.run_batch([self.athlete(1, PHOTO)],
                                  activities=[self.ride, dict(self.ride, id=8, start_date='2026-02-15T12:00:00Z',
                                                              start_date_local='2026-02-15T07:00:00Z')])
        self.assertEqual(snapshot['monthly_leaders']['2026-02'], {'name': None, 'distance': 0})

    def test_refresh_is_saved_in_both_modes_and_kept_by_full_refresh(self):
        other = {'url': PHOTO, 'refreshed_at': '2026-08-17T00:00:00+00:00'}
        self.fetch_profile.side_effect = None
        self.fetch_profile.return_value = {'profile': NEW_PHOTO}
        for full in (True, False):
            with self.subTest(full=full):
                cache = {'__photos__': {'7': dict(other)}}
                if not full:
                    cache['__metadata__'] = {'last_full_refresh': self.now.isoformat()}
                self.clients['save_activities_cache'].reset_mock()
                # Athlete 7 holds a token (spec 008 prunes photos of athletes without one).
                snapshot = self.run_batch([self.athlete(1, PHOTO), self.athlete(7, PHOTO)], cache)
                saved = self.clients['save_activities_cache'].call_args.args[0]
                self.assertEqual(saved['__photos__']['1']['url'], NEW_PHOTO)
                self.assertEqual(saved['__photos__']['7'], other)
                self.assertEqual(snapshot['data'][0]['photo_url'], NEW_PHOTO)

    def test_at_most_one_request_per_athlete_per_day(self):
        self.fetch_profile.side_effect = None
        self.fetch_profile.return_value = {'profile': NEW_PHOTO}
        cache = {'__metadata__': {'last_full_refresh': self.now.isoformat()}}
        tokens = [self.athlete(1, PHOTO), self.athlete(2, PHOTO)]
        for _ in range(3):
            self.run_batch(deepcopy(tokens), cache)
            cache = deepcopy(self.clients['save_activities_cache'].call_args.args[0])
        self.assertEqual(self.fetch_profile.call_count, 2)
        self.now += timedelta(hours=24)
        cache['__metadata__'] = {'last_full_refresh': self.now.isoformat()}
        self.run_batch(deepcopy(tokens), cache)
        self.assertEqual(self.fetch_profile.call_count, 4)

    def test_photo_failure_publishes_authorization_photo(self):
        snapshot = self.run_batch([self.athlete(1, PHOTO)])
        self.assertEqual(snapshot['data'][0]['photo_url'], PHOTO)

    def test_photo_rate_limit_stops_without_publication(self):
        self.fetch_profile.side_effect = main_script.StravaRateLimitError('limit')
        self.clients['load_tokens'].return_value = [self.athlete(1, PHOTO)]
        with patch.object(main_script, 'get_activities', return_value=[self.ride]):
            with self.assertRaises(main_script.StravaRateLimitError):
                main_script.batch_process()
        self.clients['cache_blob_client'].upload_blob.assert_not_called()

    def test_no_token_fields_are_published(self):
        snapshot = self.run_batch([self.athlete(1, PHOTO)])
        text = main_script.json.dumps(snapshot)
        for secret in ('test-access', 'test-refresh'):
            self.assertNotIn(secret, text)


# Spec 007: tie-breaking.
class TestTieKeys(unittest.TestCase):
    def test_display_key_rounds_half_up_like_the_page(self):
        cases = [((5234.65, 1), '5234.7'), ((5234.61, 1), '5234.6'), ((5234.64, 1), '5234.6'),
                 ((1.25, 1), '1.3'), ((100.4, 0), '100'), ((99.6, 0), '100'), ((48210.5, 0), '48211'),
                 ((0, 1), '0.0')]
        for (value, places), expected in cases:
            with self.subTest(value=value, places=places):
                self.assertEqual(str(main_script.display_key(value, places)), expected)

    def test_fold_name_ignores_accents_and_case(self):
        self.assertEqual(main_script.fold_name('Álvaro PÉREZ'), main_script.fold_name('alvaro perez'))
        self.assertLess(main_script.fold_name('Ángel'), main_script.fold_name('Bruno'))

    def test_id_key_orders_numeric_ids_numerically(self):
        ids = ['10', '9', 'abc', '100']
        self.assertEqual(sorted(ids, key=main_script.id_key), ['9', '10', '100', 'abc'])


class TestAnnualTies(unittest.TestCase):
    setUp = TestBatchSafety.setUp
    snapshot = TestBatchSafety.snapshot
    # (athlete id, first, last, metres, elevation); zero-distance athletes have no rides.
    ATHLETES = [
        (1, 'Ana', 'Ríos', 10000, 100), (2, 'Bruno', 'Ríos', 10000, 200),
        (3, 'Hugo', 'Paz', 7610, 70.4), (4, 'Iris', 'Paz', 7640, 69.6),
        (5, 'Zoe', 'Sol', 5000, 50), (6, 'Álvaro', 'Sol', 5000, 50),
        (7, 'Cero', 'Luz', 0, 0), (8, 'Beto', 'Luz', 0, 0),
    ]

    def publish(self, athletes):
        tokens, rides = [], {}
        for athlete_id, first, last, metres, elevation in athletes:
            access = f'test-access-{athlete_id}'
            tokens.append(dict(self.token, access_token=access,
                               athlete={'id': athlete_id, 'firstname': first, 'lastname': last}))
            rides[access] = [dict(self.ride, id=100 + athlete_id, distance=metres,
                                  total_elevation_gain=elevation)] if metres else []
        self.clients['load_tokens'].return_value = tokens
        self.clients['load_activities_cache'].return_value = {}
        with patch.object(main_script, 'get_activities',
                          side_effect=lambda access, start, end: deepcopy(rides[access])):
            main_script.batch_process()
        return self.snapshot()['data']

    def test_rule_and_shared_positions(self):
        data = self.publish(self.ATHLETES)
        self.assertEqual([(row['rank'], row['name']) for row in data], [
            (1, 'Bruno Ríos'), (2, 'Ana Ríos'),
            (3, 'Hugo Paz'), (3, 'Iris Paz'),        # 7.61 vs 7.64 km and 70.4 vs 69.6 m show as equal
            (5, 'Álvaro Sol'), (5, 'Zoe Sol'),       # accents ignored when sorting names
            (7, 'Beto Luz'), (7, 'Cero Luz'),        # everyone at 0 shares a position
        ])
        self.assertEqual(data[2]['distance'], 7.61)  # published precision is unchanged

    def test_result_never_depends_on_token_order(self):
        import random
        expected = self.publish(self.ATHLETES)
        orders = [list(reversed(self.ATHLETES))]
        rng = random.Random(7)
        for _ in range(5):
            shuffled = list(self.ATHLETES)
            rng.shuffle(shuffled)
            orders.append(shuffled)
        for order in orders:
            with self.subTest(order=[a[0] for a in order]):
                self.assertEqual(self.publish(order), expected)

    def test_equal_names_fall_back_to_athlete_id(self):
        athletes = [(10, 'Ana', 'Ruiz', 3000, 30), (9, 'Ana', 'Ruiz', 3000, 30), (11, 'Beto', 'Ruiz', 4000, 10)]
        data = self.publish(athletes)
        self.assertEqual([(row['rank'], row['athlete_id']) for row in data], [(1, '11'), (2, '9'), (2, '10')])

    def test_three_way_tie_across_the_podium(self):
        athletes = [(1, 'Uno', 'A', 9000, 90), (2, 'Dos', 'B', 8000, 80),
                    (3, 'Tres', 'C', 8000, 80), (4, 'Cuatro', 'D', 8000, 80), (5, 'Cinco', 'E', 1000, 10)]
        data = self.publish(athletes)
        self.assertEqual([row['rank'] for row in data], [1, 2, 2, 2, 5])
        self.assertEqual([row['name'] for row in data][1:4], ['Cuatro D', 'Dos B', 'Tres C'])


class TestMonthlyTies(unittest.TestCase):
    def winners(self, athletes, current_month='2026-08'):
        distance, elevation = main_script.compute_monthly_leaders_for_all_unique(athletes, current_month)
        return ({m: e.get('name') for m, e in distance.items()},
                {m: e.get('name') for m, e in elevation.items()})

    def month(self, distance, elevation, key='2026-01'):
        return {key: {'distance': distance, 'elevation': elevation}}

    def test_distance_tie_goes_to_more_elevation(self):
        # 10.04 and 10.00 km both show as 10.0 km, so elevation decides.
        athletes = [('1', 'Ana', self.month(10040, 100)), ('2', 'Bruno', self.month(10000, 200))]
        self.assertEqual(self.winners(athletes)[0]['2026-01'], 'Bruno')

    def test_elevation_tie_goes_to_more_distance(self):
        # 499.6 and 500.4 m both show as 500 m, so distance decides.
        athletes = [('1', 'Ana', self.month(9000, 499.6)), ('2', 'Bruno', self.month(8000, 500.4))]
        self.assertEqual(self.winners(athletes)[1]['2026-01'], 'Ana')

    def test_full_tie_goes_to_name_then_id(self):
        athletes = [('1', 'Zoe', self.month(10000, 100)), ('2', 'Álvaro', self.month(10000, 100))]
        self.assertEqual(self.winners(athletes)[0]['2026-01'], 'Álvaro')
        twins = [('10', 'Ana', self.month(10000, 100)), ('9', 'Ana', self.month(10000, 100))]
        distance, _ = main_script.compute_monthly_leaders_for_all_unique(twins, '2026-08')
        self.assertEqual(distance['2026-01']['athlete_id'], '9')

    def test_uniqueness_applies_before_tie_breaking(self):
        athletes = [
            ('1', 'Ana', {'2026-01': {'distance': 20000, 'elevation': 50},
                          '2026-02': {'distance': 10000, 'elevation': 900}}),
            ('2', 'Bruno', {'2026-01': {'distance': 1000, 'elevation': 10},
                            '2026-02': {'distance': 10000, 'elevation': 100}}),
        ]
        distance, _ = self.winners(athletes)
        self.assertEqual(distance, {'2026-01': 'Ana', '2026-02': 'Bruno'})

    def test_winners_never_depend_on_input_order(self):
        athletes = [('1', 'Zoe', self.month(10000, 100)), ('2', 'Álvaro', self.month(10000, 100)),
                    ('3', 'Beto', self.month(10030, 100))]
        self.assertEqual(self.winners(athletes), self.winners(list(reversed(athletes))))


# Spec 008: revoked athletes.
def http_response(status, body=None):
    response = MagicMock(status_code=status, json=MagicMock(return_value=body))
    if status >= 400:
        response.raise_for_status.side_effect = main_script.requests.HTTPError(str(status))
    return response


INVALID_REFRESH = {"message": "Bad Request",
                   "errors": [{"resource": "RefreshToken", "field": "refresh_token", "code": "invalid"}]}


INVALID_ACCESS = {"message": "Authorization Error",
                  "errors": [{"resource": "Athlete", "field": "access_token", "code": "invalid"}]}
MISSING_PERMISSION = {"message": "Authorization Error",
                      "errors": [{"resource": "AccessToken", "field": "activity:read_permission",
                                  "code": "missing"}]}


class TestRevocationSignals(unittest.TestCase):
    def setUp(self):
        self.session = self.enterContext(patch.object(main_script, 'session'))

    def test_rejected_access_token_is_not_a_revocation_by_itself(self):
        # Spec 010: Strava answers an expired or replaced token with the same 401.
        self.session.get.return_value = http_response(401, INVALID_ACCESS)
        for call in (lambda: main_script.get_activities('test-access', 0, 1),
                     lambda: main_script.fetch_athlete_profile('test-access')):
            with self.assertRaises(main_script.StravaAccessTokenRejected) as caught:
                call()
            self.assertFalse(caught.exception.missing_permission)

    def test_missing_activity_permission_is_recognized(self):
        self.session.get.return_value = http_response(401, MISSING_PERMISSION)
        with self.assertRaises(main_script.StravaAccessTokenRejected) as caught:
            main_script.get_activities('test-access', 0, 1)
        self.assertTrue(caught.exception.missing_permission)

    def test_revoked_refresh_token(self):
        for response in (http_response(401), http_response(400, INVALID_REFRESH)):
            with self.subTest(status=response.status_code):
                self.session.post.return_value = response
                with self.assertRaises(main_script.StravaAuthorizationRevoked):
                    main_script.refresh_access_token('test-refresh')

    def test_other_failures_are_not_revocations(self):
        other_400 = {"errors": [{"resource": "Application", "field": "client_id", "code": "invalid"}]}
        cases = [(http_response(400, other_400), 'post'), (http_response(400, 'not json'), 'post'),
                 (http_response(500), 'post'), (http_response(403), 'get'), (http_response(500), 'get')]
        for response, method in cases:
            with self.subTest(status=response.status_code, method=method):
                getattr(self.session, method).return_value = response
                call = (lambda: main_script.refresh_access_token('test-refresh')) if method == 'post' \
                    else (lambda: main_script.get_activities('test-access', 0, 1))
                with self.assertRaises(main_script.requests.HTTPError):
                    call()

    def test_resolve_photo_propagates_revocation(self):
        token = {'athlete': {'id': 1, 'profile': PHOTO}, 'access_token': 'test-access'}
        with patch.object(main_script, 'fetch_athlete_profile',
                          side_effect=main_script.StravaAuthorizationRevoked('revoked')):
            with self.assertRaises(main_script.StravaAuthorizationRevoked):
                main_script.resolve_photo(token, '1', {}, datetime(2026, 8, 17, tzinfo=timezone.utc))


class TestRevokedAthleteBatch(unittest.TestCase):
    setUp = TestBatchSafety.setUp
    snapshot = TestBatchSafety.snapshot

    def athletes(self, count):
        return [dict(self.token, access_token=f'test-access-{i}', refresh_token=f'test-refresh-{i}',
                     athlete={'id': i, 'firstname': f'Rider{i}', 'lastname': 'Test'})
                for i in range(1, count + 1)]

    def run_batch(self, tokens, revoked=(), failing=(), full=False):
        self.clients['load_tokens'].return_value = tokens
        cache = {} if full else {'__metadata__': {'last_full_refresh': self.now.isoformat()}}
        self.clients['load_activities_cache'].return_value = cache

        def activities(access_token, start, end):
            athlete = int(access_token.rsplit('-', 1)[1])
            if athlete in revoked:
                raise main_script.StravaAuthorizationRevoked('revoked')
            if athlete in failing:
                raise main_script.requests.HTTPError('500')
            return [dict(self.ride, id=100 + athlete)]

        self.remove = self.enterContext(patch.object(main_script, 'remove_revoked_tokens', create=True))
        with patch.object(main_script, 'get_activities', side_effect=activities):
            main_script.batch_process()
        return cache

    def test_revoked_athlete_is_skipped_and_others_publish(self):
        for full in (True, False):
            with self.subTest(full=full):
                with self.assertLogs(level='INFO') as logs:
                    self.run_batch(self.athletes(3), revoked={2}, full=full)
                names = [row['name'] for row in self.snapshot()['data']]
                self.assertEqual(sorted(names), ['Rider1 Test', 'Rider3 Test'])
                self.assertIn('Athlete 2 revoked access', '\n'.join(logs.output))
                self.assertNotIn('test-refresh', '\n'.join(logs.output))
                self.assertNotIn('test-access', '\n'.join(logs.output))

    def test_transient_failures_still_abort(self):
        with self.assertRaisesRegex(RuntimeError, 'processing failed: 3'):
            self.run_batch(self.athletes(3), revoked={2}, failing={3})
        self.clients['cache_blob_client'].upload_blob.assert_not_called()

    def test_mass_revocation_deletes_and_publishes_nothing(self):
        for count, revoked in ((2, {1, 2}), (3, {1, 2}), (4, {1, 2, 3})):
            with self.subTest(count=count, revoked=revoked):
                self.clients['cache_blob_client'].reset_mock()
                with self.assertRaisesRegex(RuntimeError, 'revoked'):
                    self.run_batch(self.athletes(count), revoked=revoked)
                self.remove.assert_not_called()
                self.clients['cache_blob_client'].upload_blob.assert_not_called()

    def test_half_or_single_revocations_are_not_mass(self):
        for count, revoked in ((1, {1}), (4, {1, 2})):
            with self.subTest(count=count, revoked=revoked):
                self.clients['cache_blob_client'].reset_mock()
                self.run_batch(self.athletes(count), revoked=revoked)
                self.clients['cache_blob_client'].upload_blob.assert_called_once()


class TestRemoveRevokedTokens(unittest.TestCase):
    setUp = TestTokenValidation.setUp
    downloader = TestTokenValidation.downloader

    def record(self, athlete_id, refresh):
        return {'athlete': {'id': athlete_id}, 'refresh_token': refresh, 'expires_at': 100}

    def written(self):
        return main_script.json.loads(self.client.upload_blob.call_args.args[0])

    def test_removes_every_record_for_the_athlete(self):
        other = self.record(3, 'test-other')
        self.client.download_blob.return_value = self.downloader(
            [self.record(2, 'test-used'), None, other, dict(self.record('2', 'test-stale'), expires_at=50)])
        main_script.remove_revoked_tokens([('2', 'test-used')])
        self.assertEqual(self.written(), [None, other])  # remaining records keep their order
        kwargs = self.client.upload_blob.call_args.kwargs
        self.assertEqual(kwargs['match_condition'], main_script.MatchConditions.IfNotModified)

    def test_keeps_a_concurrent_reauthorization(self):
        self.client.download_blob.return_value = self.downloader([self.record(2, 'test-new-login')])
        with self.assertLogs(level='WARNING') as logs:
            main_script.remove_revoked_tokens([('2', 'test-used')])
        self.client.upload_blob.assert_not_called()
        self.assertNotIn('test-', '\n'.join(logs.output))

    def test_retries_on_concurrent_write(self):
        other = self.record(3, 'test-other')
        self.client.download_blob.side_effect = [
            self.downloader([self.record(2, 'test-used')]),
            self.downloader([self.record(2, 'test-used'), other], 'etag-2'),
        ]
        self.client.upload_blob.side_effect = [main_script.ResourceModifiedError('conflict'), None]
        main_script.remove_revoked_tokens([('2', 'test-used')])
        self.assertEqual(self.written(), [other])
        self.assertEqual(self.client.upload_blob.call_args.kwargs['etag'], 'etag-2')

    def test_already_gone_writes_nothing(self):
        self.client.download_blob.return_value = self.downloader([self.record(3, 'test-other')])
        main_script.remove_revoked_tokens([('2', 'test-used')])
        self.client.upload_blob.assert_not_called()


class TestRevokedAthleteCleanup(unittest.TestCase):
    setUp = TestBatchSafety.setUp
    athletes = TestRevokedAthleteBatch.athletes

    def run_batch(self, tokens, cache, revoked=(), full=False):
        self.clients['load_tokens'].return_value = tokens
        if not full:
            cache['__metadata__'] = {'last_full_refresh': self.now.isoformat()}
        self.clients['load_activities_cache'].return_value = cache

        def activities(access_token, start, end):
            athlete = int(access_token.rsplit('-', 1)[1])
            if athlete in revoked:
                raise main_script.StravaAuthorizationRevoked('revoked')
            return [dict(self.ride, id=100 + athlete)]

        self.remove = self.enterContext(patch.object(main_script, 'remove_revoked_tokens'))
        with patch.object(main_script, 'get_activities', side_effect=activities) as fetch:
            main_script.batch_process()
        return self.clients['save_activities_cache'].call_args.args[0], fetch

    def test_revoked_athlete_cache_and_photo_are_deleted(self):
        for full in (True, False):
            with self.subTest(full=full):
                cache = {'1': [dict(self.ride, id=101)], '2': [dict(self.ride, id=102)],
                         '__photos__': {'1': {'url': None, 'refreshed_at': self.now.isoformat()},
                                        '2': {'url': None, 'refreshed_at': self.now.isoformat()}}}
                saved, _ = self.run_batch(self.athletes(3), cache, revoked={2}, full=full)
                self.assertNotIn('2', saved)
                self.assertNotIn('2', saved['__photos__'])
                self.assertIn('1', saved)
                self.remove.assert_called_once_with([('2', 'test-refresh-2')])

    def test_orphaned_cache_entries_are_pruned(self):
        cache = {'1': [dict(self.ride, id=101)], '9': [dict(self.ride, id=109)],
                 '__photos__': {'9': {'url': None, 'refreshed_at': self.now.isoformat()}}}
        saved, _ = self.run_batch(self.athletes(1), cache)
        self.assertNotIn('9', saved)
        self.assertNotIn('9', saved['__photos__'])
        self.assertIn('__metadata__', saved)
        self.remove.assert_not_called()

    def test_reconnected_athlete_is_fetched_from_year_start(self):
        saved, fetch = self.run_batch(self.athletes(2), {'1': [dict(self.ride, id=101)]})
        starts = {call.args[0]: call.args[1] for call in fetch.call_args_list}
        year_start = int(datetime(2026, 1, 1, tzinfo=main_script.PANAMA_TZ).timestamp())
        self.assertEqual(starts['test-access-2'], year_start)
        self.assertIn('2', saved)


class TestFinalWinners(unittest.TestCase):
    def test_month_is_final_seven_days_after_it_ends(self):
        panama = main_script.PANAMA_TZ
        self.assertFalse(main_script.month_is_final('2026-08', datetime(2026, 9, 7, 23, 59, tzinfo=panama)))
        self.assertTrue(main_script.month_is_final('2026-08', datetime(2026, 9, 8, 0, 0, tzinfo=panama)))
        self.assertTrue(main_script.month_is_final('2026-12', datetime(2027, 1, 8, tzinfo=panama)))
        # 04:59 UTC on Sept 8 is still Sept 7 in Panama.
        self.assertFalse(main_script.month_is_final('2026-08', datetime(2026, 9, 8, 4, 59, tzinfo=timezone.utc)))

    def stats(self, athlete_id, name, months):
        return (athlete_id, name, {m: {'distance': d, 'elevation': e} for m, (d, e) in months.items()})

    def test_final_months_are_used_as_stored_and_count_for_uniqueness(self):
        final = {'2026-01': {'distance': {'athlete_id': '1', 'name': 'Ana', 'distance': 10.0},
                             'elevation': {'athlete_id': '99', 'name': 'Old Rider', 'elevation': 900.0}}}
        athletes = [self.stats('1', 'Ana', {'2026-01': (1000, 5), '2026-02': (50000, 5)}),
                    self.stats('2', 'Bo', {'2026-01': (90000, 800), '2026-02': (40000, 600)})]
        distance, elevation = main_script.compute_monthly_leaders_for_all_unique(
            athletes, current_month='2026-08', final=final)
        self.assertEqual(distance['2026-01'], final['2026-01']['distance'])
        self.assertEqual(elevation['2026-01'], final['2026-01']['elevation'])
        self.assertEqual(distance['2026-02']['athlete_id'], '2')  # Ana already won January
        self.assertEqual(elevation['2026-02']['athlete_id'], '2')

    def test_final_month_without_remaining_activity_is_still_published(self):
        final = {'2026-03': {'distance': {'athlete_id': '99', 'name': 'Old Rider', 'distance': 300.0},
                             'elevation': {'name': None, 'elevation': 0}}}
        distance, elevation = main_script.compute_monthly_leaders_for_all_unique(
            [], current_month='2026-08', final=final)
        self.assertEqual(distance, {'2026-03': final['2026-03']['distance']})
        self.assertEqual(elevation, {'2026-03': {'name': None, 'elevation': 0}})


class TestFinalWinnersBatch(unittest.TestCase):
    setUp = TestBatchSafety.setUp
    snapshot = TestBatchSafety.snapshot

    def run_batch(self, cache, rides=None, full=False):
        if not full:
            cache['__metadata__'] = {'last_full_refresh': self.now.isoformat()}
        self.clients['load_activities_cache'].return_value = cache
        with patch.object(main_script, 'get_activities', return_value=rides or [self.ride]):
            main_script.batch_process()
        return self.snapshot(), self.clients['save_activities_cache'].call_args.args[0]

    def test_backfill_freezes_final_months_without_changing_output(self):
        snapshot, saved = self.run_batch({})
        self.assertEqual(saved['__winners__'], {'2026-01': {
            'distance': {'athlete_id': '1', 'name': 'Test Rider', 'distance': 10.0},
            'elevation': {'athlete_id': '1', 'name': 'Test Rider', 'elevation': 100}}})
        self.assertEqual(snapshot['monthly_leaders']['2026-01'],
                         {'athlete_id': '1', 'name': 'Test Rider', 'distance': 10.0, 'photo_url': None})

    def test_final_winners_do_not_change_and_departed_winner_has_no_photo(self):
        frozen = {'2026-01': {'distance': {'athlete_id': '99', 'name': 'Old Rider', 'distance': 5.0},
                              'elevation': {'athlete_id': '99', 'name': 'Old Rider', 'elevation': 50}}}
        for full in (True, False):
            with self.subTest(full=full):
                snapshot, saved = self.run_batch({'__winners__': deepcopy(frozen)}, full=full)
                self.assertEqual(snapshot['monthly_leaders']['2026-01'],
                                 {'athlete_id': '99', 'name': 'Old Rider', 'distance': 5.0, 'photo_url': None})
                self.assertEqual(snapshot['elevation_monthly_leaders']['2026-01']['athlete_id'], '99')
                self.assertEqual(saved['__winners__'], frozen)

    def test_months_in_grace_period_are_recomputed(self):
        self.now = datetime(2026, 8, 5, 12, tzinfo=timezone.utc)
        july = dict(self.ride, id=8, start_date='2026-07-20T12:00:00Z', start_date_local='2026-07-20T07:00:00Z')
        snapshot, saved = self.run_batch({}, rides=[self.ride, july])
        self.assertIn('2026-07', snapshot['monthly_leaders'])
        self.assertNotIn('2026-07', saved['__winners__'])
        self.assertIn('2026-01', saved['__winners__'])

    def test_failed_runs_never_freeze_winners(self):
        second = dict(self.token, access_token='test-access-2', athlete={'id': 2, 'firstname': 'B', 'lastname': 'C'})
        self.clients['load_tokens'].return_value = [self.token, second]
        cache = {'__metadata__': {'last_full_refresh': self.now.isoformat()}}
        self.clients['load_activities_cache'].return_value = cache

        def activities(access_token, start, end):
            if access_token == 'test-access-2':
                raise main_script.requests.HTTPError('500')
            return [self.ride]

        with patch.object(main_script, 'get_activities', side_effect=activities):
            with self.assertRaisesRegex(RuntimeError, 'processing failed'):
                main_script.batch_process()
        saved = self.clients['save_activities_cache'].call_args
        self.assertNotIn('__winners__', saved.args[0] if saved else cache)

    def test_previous_year_winners_are_dropped(self):
        cache = {'__winners__': {'2025-12': {'distance': {'name': None, 'distance': 0},
                                             'elevation': {'name': None, 'elevation': 0}}}}
        snapshot, saved = self.run_batch(cache)
        self.assertNotIn('2025-12', saved['__winners__'])
        self.assertNotIn('2025-12', snapshot['monthly_leaders'])



class TestChallengeWindow(unittest.TestCase):
    """Spec 012: which challenges are published and which rides count."""

    CHALLENGE = {'id': 'navidad-2026', 'name': 'Reto Navideño', 'theme': 'navidad',
                 'start': '2026-12-01', 'end': '2026-12-31'}

    def test_published_from_thirty_days_before_until_thirty_one_days_after(self):
        visible = lambda day: main_script.visible_challenges(day, (self.CHALLENGE,))
        self.assertEqual(visible(date(2026, 10, 31)), [])
        self.assertEqual(visible(date(2026, 11, 1)), [self.CHALLENGE])
        self.assertEqual(visible(date(2026, 12, 15)), [self.CHALLENGE])
        self.assertEqual(visible(date(2027, 1, 31)), [self.CHALLENGE])
        self.assertEqual(visible(date(2027, 2, 1)), [])

    def test_defined_challenges_stay_inside_one_calendar_year(self):
        for challenge in main_script.CHALLENGES:
            with self.subTest(challenge=challenge['id']):
                start = date.fromisoformat(challenge['start'])
                end = date.fromisoformat(challenge['end'])
                self.assertLessEqual(start, end)
                self.assertEqual(start.year, end.year)
        self.assertIn(self.CHALLENGE, main_script.CHALLENGES)

    def test_only_rides_on_challenge_days_count_by_local_date(self):
        def ride(local, distance=1000, elevation=10):
            return {'id': local, 'start_date': local, 'start_date_local': local,
                    'distance': distance, 'total_elevation_gain': elevation}
        rides = [ride('2026-11-30T23:59:00Z'), ride('2026-12-01T00:00:00Z'),
                 ride('2026-12-31T23:59:00Z', 2500, 30), ride('2027-01-01T00:00:00Z'),
                 {'id': 9, 'start_date': '2026-12-10T12:00:00Z', 'distance': 500}]
        self.assertEqual(main_script.challenge_totals(rides, self.CHALLENGE), (3, 4000, 40))

    def test_standings_use_the_annual_tie_rule(self):
        rows = [{'athlete_id': '2', 'name': 'Bo', 'activities': 1, 'distance': 50.0, 'elevation': 10},
                {'athlete_id': '1', 'name': 'Ana', 'activities': 2, 'distance': 50.0, 'elevation': 10},
                {'athlete_id': '3', 'name': 'Cy', 'activities': 3, 'distance': 80.0, 'elevation': 0}]
        standings = main_script.challenge_standings(rows)
        self.assertEqual([(r['rank'], r['athlete_id']) for r in standings],
                         [(1, '3'), (2, '1'), (2, '2')])


class TestChallengeBatch(unittest.TestCase):
    """Spec 012: challenge standings in the published snapshot."""

    setUp = TestBatchSafety.setUp
    snapshot = TestBatchSafety.snapshot

    def december(self, day, distance=20000, elevation=150, ride_id=None):
        return dict(self.ride, id=ride_id or day,
                    start_date=f'2026-12-{day:02d}T12:00:00Z',
                    start_date_local=f'2026-12-{day:02d}T07:00:00Z',
                    distance=distance, total_elevation_gain=elevation)

    def run_batch(self, cache=None, rides=None, full=False, tokens=None, failing=()):
        cache = {} if cache is None else cache
        if not full:
            cache['__metadata__'] = {'last_full_refresh': self.now.isoformat()}
        self.clients['load_activities_cache'].return_value = cache
        if tokens:
            self.clients['load_tokens'].return_value = tokens

        def activities(access_token, start, end):
            if access_token in failing:
                raise main_script.requests.HTTPError('500')
            return rides.get(access_token, []) if isinstance(rides, dict) else (rides or [self.ride])

        with patch.object(main_script, 'get_activities', side_effect=activities):
            main_script.batch_process()
        saved = self.clients['save_activities_cache'].call_args
        return self.snapshot(), (saved.args[0] if saved else None)

    def second_token(self):
        return dict(self.token, access_token='test-access-2', refresh_token='test-refresh-2',
                    athlete={'id': 2, 'firstname': 'Bea', 'lastname': 'Mora'})

    def test_announced_challenge_is_published_without_standings(self):
        self.now = datetime(2026, 11, 23, 15, tzinfo=timezone.utc)
        snapshot, _ = self.run_batch()
        self.assertEqual(snapshot['challenges'], [{
            'id': 'navidad-2026', 'name': 'Reto Navideño', 'theme': 'navidad',
            'start': '2026-12-01', 'end': '2026-12-31', 'standings': []}])

    def test_no_challenge_outside_the_window(self):
        snapshot, _ = self.run_batch()  # 17 August
        self.assertEqual(snapshot['challenges'], [])
        self.assertIn('data', snapshot)

    def test_live_standings_rank_december_rides_only_in_both_modes(self):
        self.now = datetime(2026, 12, 10, 15, tzinfo=timezone.utc)
        rides = {'test-access': [self.ride, self.december(2), self.december(5)],
                 'test-access-2': [self.december(3, distance=50000, elevation=300)]}
        for full in (True, False):
            with self.subTest(full=full):
                self.clients['cache_blob_client'].reset_mock()
                self.clients['save_activities_cache'].reset_mock()
                snapshot, saved = self.run_batch(
                    rides=rides, full=full, tokens=[self.token, self.second_token()])
                standings = snapshot['challenges'][0]['standings']
                self.assertEqual(standings, [
                    {'rank': 1, 'athlete_id': '2', 'name': 'Bea Mora', 'activities': 1,
                     'distance': 50.0, 'elevation': 300, 'photo_url': None},
                    {'rank': 2, 'athlete_id': '1', 'name': 'Test Rider', 'activities': 2,
                     'distance': 40.0, 'elevation': 300, 'photo_url': None},
                ])
                # The annual ranking still counts every ride of the year.
                annual = {row['athlete_id']: row for row in snapshot['data']}
                self.assertEqual(annual['1']['activities'], 3)
                self.assertEqual(saved['__challenges__']['navidad-2026'],
                                 [{k: v for k, v in row.items() if k != 'photo_url'}
                                  for row in standings])

    def test_athletes_without_december_rides_are_left_out(self):
        self.now = datetime(2026, 12, 10, 15, tzinfo=timezone.utc)
        snapshot, _ = self.run_batch(
            rides={'test-access': [self.ride], 'test-access-2': [self.december(4)]},
            tokens=[self.token, self.second_token()])
        self.assertEqual([r['athlete_id'] for r in snapshot['challenges'][0]['standings']], ['2'])
        self.assertEqual(len(snapshot['data']), 2)

    def test_published_standings_carry_current_photos(self):
        self.now = datetime(2026, 12, 10, 15, tzinfo=timezone.utc)
        photo = 'https://dgalywyr863hv.cloudfront.net/pictures/athletes/1/large.jpg'
        self.fetch_profile.side_effect = None
        self.fetch_profile.return_value = {'profile': photo}
        snapshot, saved = self.run_batch(rides=[self.december(2)])
        self.assertEqual(snapshot['challenges'][0]['standings'][0]['photo_url'], photo)
        self.assertNotIn('photo_url', saved['__challenges__']['navidad-2026'][0])

    def test_after_the_last_day_saved_standings_are_final(self):
        # 1 January 2027 in Panama: this year's cache has no December rides.
        self.now = datetime(2027, 1, 1, 6, tzinfo=timezone.utc)
        final = [{'rank': 1, 'athlete_id': '99', 'name': 'Old Rider', 'activities': 30,
                  'distance': 900.0, 'elevation': 7000}]
        for full in (True, False):
            with self.subTest(full=full):
                self.clients['cache_blob_client'].reset_mock()
                cache = {'__challenges__': {'navidad-2026': deepcopy(final)}}
                snapshot, saved = self.run_batch(cache=cache, full=full, rides=[
                    dict(self.ride, start_date='2027-01-01T05:30:00Z',
                         start_date_local='2027-01-01T00:30:00Z')])
                self.assertEqual(snapshot['challenges'][0]['standings'],
                                 [dict(final[0], photo_url=None)])
                if saved is not None:
                    self.assertEqual(saved['__challenges__'], {'navidad-2026': final})

    def test_failed_runs_never_save_standings(self):
        self.now = datetime(2026, 12, 10, 15, tzinfo=timezone.utc)
        self.clients['load_tokens'].return_value = [self.token, self.second_token()]
        cache = {'__metadata__': {'last_full_refresh': self.now.isoformat()}}
        self.clients['load_activities_cache'].return_value = cache

        def activities(access_token, start, end):
            if access_token == 'test-access-2':
                raise main_script.requests.HTTPError('500')
            return [self.december(2)]

        with patch.object(main_script, 'get_activities', side_effect=activities):
            with self.assertRaisesRegex(RuntimeError, 'processing failed'):
                main_script.batch_process()
        saved = self.clients['save_activities_cache'].call_args
        self.assertNotIn('__challenges__', saved.args[0] if saved else cache)
        self.clients['cache_blob_client'].upload_blob.assert_not_called()

    def test_challenge_key_is_not_treated_as_an_athlete(self):
        self.now = datetime(2026, 12, 10, 15, tzinfo=timezone.utc)
        cache = {'__challenges__': {'navidad-2026': []}}
        snapshot, saved = self.run_batch(cache=cache, rides=[self.december(2)])
        self.assertEqual([row['athlete_id'] for row in snapshot['data']], ['1'])
        self.assertIn('__challenges__', saved)

    def test_saved_standings_are_dropped_once_the_challenge_is_hidden(self):
        self.now = datetime(2027, 2, 5, 15, tzinfo=timezone.utc)
        cache = {'__challenges__': {'navidad-2026': []}}
        snapshot, saved = self.run_batch(cache=cache, rides=[])
        self.assertEqual(snapshot['challenges'], [])
        self.assertNotIn('__challenges__', saved)


class TestPinnedDependencies(unittest.TestCase):
    """Spec 009: every installed package pinned and hash-verified."""

    def requirements(self, name):
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), name)
        with open(path, encoding='utf-8') as handle:
            text = handle.read().replace('\\\n', ' ')
        return [line.split('#', 1)[0].strip() for line in text.splitlines()
                if line.split('#', 1)[0].strip()]

    def test_requirements_are_locked_with_hashes(self):
        locked = set()
        for line in self.requirements('requirements.txt'):
            with self.subTest(line=line[:60]):
                self.assertRegex(line, r'^[A-Za-z0-9._\[\]-]+==[^\s;]+')
                self.assertIn('--hash=sha256:', line)
            locked.add(re.split(r'[=\[;]', line, 1)[0].lower().replace('_', '-'))
        direct = {line.lower() for line in self.requirements('requirements-direct.txt')}
        self.assertEqual(direct, {'azure-functions', 'requests', 'azure-storage-blob', 'certifi'})
        self.assertLessEqual(direct, locked)


# Spec 010: a rejected access token never deletes an active athlete.
class TestRejectedAccessToken(unittest.TestCase):
    setUp = TestBatchSafety.setUp
    snapshot = TestBatchSafety.snapshot
    athletes = TestRevokedAthleteBatch.athletes

    def run_batch(self, tokens, activities, refresh=None):
        self.clients['load_tokens'].return_value = tokens
        self.clients['load_activities_cache'].return_value = {
            '__metadata__': {'last_full_refresh': self.now.isoformat()}}
        self.remove = self.enterContext(patch.object(main_script, 'remove_revoked_tokens'))
        self.refresh = self.enterContext(patch.object(
            main_script, 'refresh_access_token',
            side_effect=refresh or (lambda used: {
                'access_token': used.replace('refresh', 'access') + '-new',
                'refresh_token': used + '-new', 'expires_at': 9999999999})))
        with patch.object(main_script, 'get_activities', side_effect=activities):
            main_script.batch_process()

    def rejected(self, athlete, missing_permission=False):
        def activities(access_token, start, end):
            if access_token == f'test-access-{athlete}':
                raise main_script.StravaAccessTokenRejected(
                    'rejected', missing_permission=missing_permission)
            return [dict(self.ride, id=int(access_token.split('-')[2]))]
        return activities

    def test_rejected_token_is_refreshed_and_athlete_stays(self):
        self.run_batch(self.athletes(3), self.rejected(2))
        self.refresh.assert_called_once_with('test-refresh-2')
        names = sorted(row['name'] for row in self.snapshot()['data'])
        self.assertEqual(names, ['Rider1 Test', 'Rider2 Test', 'Rider3 Test'])
        self.remove.assert_not_called()
        saved = self.clients['save_tokens'].call_args.args[0]
        self.assertEqual([(token['refresh_token'], used) for token, used in saved],
                         [('test-refresh-2-new', 'test-refresh-2')])

    def test_rejected_refresh_after_401_is_a_revocation(self):
        def refresh(used):
            raise main_script.StravaAuthorizationRevoked('revoked')
        self.run_batch(self.athletes(3), self.rejected(2), refresh=refresh)
        names = sorted(row['name'] for row in self.snapshot()['data'])
        self.assertEqual(names, ['Rider1 Test', 'Rider3 Test'])
        self.assertEqual(self.remove.call_args.args[0], [('2', 'test-refresh-2')])

    def test_repeated_401_after_refresh_is_an_ordinary_failure(self):
        def activities(access_token, start, end):
            if access_token.startswith('test-access-2'):
                raise main_script.StravaAccessTokenRejected('rejected')
            return [dict(self.ride, id=1)]
        with self.assertRaisesRegex(RuntimeError, 'processing failed: 2'):
            self.run_batch(self.athletes(3), activities)
        self.remove.assert_not_called()
        self.clients['cache_blob_client'].upload_blob.assert_not_called()

    def test_missing_permission_keeps_data_and_does_not_refresh(self):
        with self.assertLogs(level='ERROR') as logs, \
             self.assertRaisesRegex(RuntimeError, 'processing failed: 2'):
            self.run_batch(self.athletes(3), self.rejected(2, missing_permission=True))
        self.assertIn('permission to read activities', '\n'.join(logs.output))
        self.refresh.assert_not_called()
        self.remove.assert_not_called()
        self.clients['cache_blob_client'].upload_blob.assert_not_called()

    def test_profile_401_is_retried_with_a_refreshed_token(self):
        seen = []
        def profile(access_token):
            seen.append(access_token)
            if access_token == 'test-access-1':
                raise main_script.StravaAccessTokenRejected('rejected')
            return {'profile': None}
        self.fetch_profile.side_effect = profile
        self.run_batch(self.athletes(1), lambda token, start, end: [self.ride])
        self.assertEqual(seen, ['test-access-1', 'test-access-1-new'])
        self.remove.assert_not_called()
        self.assertEqual(len(self.snapshot()['data']), 1)


class TestTokenRefreshMargin(unittest.TestCase):
    def test_token_close_to_expiry_is_refreshed_early(self):
        for seconds_left, refreshed in ((60, True), (599, True), (3600, False)):
            with self.subTest(seconds_left=seconds_left):
                token = {'access_token': 'test-old', 'refresh_token': 'test-refresh',
                         'expires_at': time.time() + seconds_left}
                with patch.object(main_script, 'refresh_access_token', return_value={
                        'access_token': 'test-new', 'expires_at': time.time() + 21600}) as call:
                    main_script.get_valid_access_token(token)
                self.assertEqual(call.called, refreshed)

    def test_force_refreshes_an_unexpired_token(self):
        token = {'access_token': 'test-old', 'refresh_token': 'test-refresh',
                 'expires_at': time.time() + 21600}
        with patch.object(main_script, 'refresh_access_token',
                          return_value={'access_token': 'test-new'}) as call:
            self.assertEqual(main_script.get_valid_access_token(token, force=True), 'test-new')
        call.assert_called_once_with('test-refresh')


# Spec 011: a refreshed token is saved before anything else can fail.
class TestRefreshedTokensSavedAtOnce(unittest.TestCase):
    setUp = TestBatchSafety.setUp

    def test_token_is_saved_before_activities_are_fetched(self):
        order = []
        self.clients['save_tokens'].side_effect = lambda updates: order.append(
            ('save', updates[0][0]['access_token'], updates[0][1]))
        def activities(access_token, start, end):
            order.append(('fetch', access_token))
            raise RuntimeError('crash after refresh')
        with patch.object(main_script, 'get_valid_access_token', return_value='test-rotated'), \
             patch.object(main_script, 'get_activities', side_effect=activities):
            with self.assertRaises(RuntimeError):
                main_script.batch_process()
        self.assertEqual(order, [('save', 'test-rotated', 'test-refresh'),
                                 ('fetch', 'test-rotated')])
        self.clients['cache_blob_client'].upload_blob.assert_not_called()

    def test_failed_save_is_an_athlete_failure_without_leaking_detail(self):
        self.clients['save_tokens'].side_effect = RuntimeError('storage down')
        with patch.object(main_script, 'get_valid_access_token', return_value='test-rotated'), \
             patch.object(main_script, 'get_activities') as fetch, \
             self.assertLogs(level='ERROR') as logs:
            with self.assertRaisesRegex(RuntimeError, 'processing failed: 1'):
                main_script.batch_process()
        fetch.assert_not_called()
        self.assertNotIn('test-rotated', '\n'.join(logs.output))
        self.clients['cache_blob_client'].upload_blob.assert_not_called()

    def test_unchanged_token_is_not_saved(self):
        with patch.object(main_script, 'get_activities', return_value=[]):
            main_script.batch_process()
        self.clients['save_tokens'].assert_not_called()


# Spec 013: Strava webhooks.
import json
import types
import webhook
import azure.functions as func

webhook_adapter_spec = importlib.util.spec_from_file_location(
    'strava_webhook_adapter',
    os.path.join(os.path.dirname(os.path.abspath(__file__)), 'strava_webhook', '__init__.py'))
webhook_adapter = importlib.util.module_from_spec(webhook_adapter_spec)
webhook_adapter_spec.loader.exec_module(webhook_adapter)


def strava_event(**fields):
    event = {'object_type': 'activity', 'object_id': 55, 'aspect_type': 'create',
             'owner_id': 1, 'subscription_id': 9, 'event_time': 1795000000, 'updates': {}}
    event.update(fields)
    return event


class TestWebhookSubscriptionCheck(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(webhook, 'STRAVA_WEBHOOK_VERIFY_TOKEN', 'test-verify'))

    def check(self, **params):
        query = {'hub.mode': 'subscribe', 'hub.challenge': 'abc', 'hub.verify_token': 'test-verify'}
        query.update(params)
        return webhook.validate_subscription({k: v for k, v in query.items() if v is not None})

    def test_matching_token_echoes_the_challenge(self):
        self.assertEqual(self.check(), (200, {'hub.challenge': 'abc'}))

    def test_wrong_or_missing_values_are_refused(self):
        for params in ({'hub.verify_token': 'other'}, {'hub.verify_token': None},
                       {'hub.mode': 'unsubscribe'}, {'hub.challenge': None}):
            with self.subTest(params=params), self.assertLogs(level='WARNING'):
                self.assertEqual(self.check(**params), (403, None))

    def test_unconfigured_token_refuses_everything(self):
        with patch.object(webhook, 'STRAVA_WEBHOOK_VERIFY_TOKEN', ''), self.assertLogs(level='WARNING'):
            self.assertEqual(self.check(**{'hub.verify_token': ''}), (403, None))


class TestWebhookEvents(unittest.TestCase):
    def setUp(self):
        self.container = MagicMock()
        self.enterContext(patch.object(webhook, '_container_client', self.container))
        self.enterContext(patch.object(webhook, 'STRAVA_WEBHOOK_SUBSCRIPTION_ID', '9'))

    def receive(self, payload):
        return webhook.receive_event(json.dumps(payload).encode())

    def test_activity_event_is_saved_with_a_time_ordered_name(self):
        for aspect in ('create', 'update', 'delete'):
            with self.subTest(aspect=aspect):
                self.container.reset_mock()
                self.assertEqual(self.receive(strava_event(aspect_type=aspect)), 200)
                name, body = self.container.upload_blob.call_args.args
                self.assertTrue(name.startswith('webhook-events/001795000000-'))
                self.assertEqual(json.loads(body), {
                    'object_type': 'activity', 'object_id': 55, 'aspect_type': aspect,
                    'owner_id': 1, 'event_time': 1795000000})

    def test_deauthorization_is_saved_and_other_athlete_updates_ignored(self):
        self.assertEqual(self.receive(strava_event(
            object_type='athlete', object_id=1, aspect_type='update',
            updates={'authorized': 'false'})), 200)
        self.assertEqual(json.loads(self.container.upload_blob.call_args.args[1])['aspect_type'],
                         'deauthorize')
        self.container.reset_mock()
        self.assertEqual(self.receive(strava_event(
            object_type='athlete', object_id=1, aspect_type='update', updates={'name': 'x'})), 200)
        self.container.upload_blob.assert_not_called()

    def test_other_subscription_is_ignored(self):
        with self.assertLogs(level='WARNING'):
            self.assertEqual(self.receive(strava_event(subscription_id=10)), 200)
        self.container.upload_blob.assert_not_called()

    def test_malformed_events_are_rejected_without_saving(self):
        bad = [strava_event(object_type='route'), strava_event(aspect_type='move'),
               strava_event(object_id=True), strava_event(owner_id='1'),
               strava_event(event_time=None), [strava_event()]]
        for payload in bad:
            with self.subTest(payload=payload), self.assertLogs(level='WARNING'):
                self.assertEqual(self.receive(payload), 400)
        with self.assertLogs(level='WARNING'):
            self.assertEqual(webhook.receive_event(b'not json'), 400)
        self.container.upload_blob.assert_not_called()

    def test_adapter_answers_strava(self):
        get = func.HttpRequest('GET', '/api/strava/webhook', body=b'', params={
            'hub.mode': 'subscribe', 'hub.challenge': 'abc', 'hub.verify_token': 'test-verify'})
        with patch.object(webhook, 'STRAVA_WEBHOOK_VERIFY_TOKEN', 'test-verify'):
            response = webhook_adapter.main(get)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(json.loads(response.get_body()), {'hub.challenge': 'abc'})

        post = func.HttpRequest('POST', '/api/strava/webhook',
                                body=json.dumps(strava_event()).encode())
        self.assertEqual(webhook_adapter.main(post).status_code, 200)
        self.container.upload_blob.side_effect = RuntimeError('storage down')
        with self.assertLogs(level='ERROR'):
            self.assertEqual(webhook_adapter.main(post).status_code, 500)


class TestPollingDue(unittest.TestCase):
    def at(self, hour, minute, second=0):
        return datetime(2026, 12, 5, hour, minute, second, tzinfo=main_script.PANAMA_TZ)

    def test_only_the_first_run_of_each_hour_polls(self):
        self.assertTrue(main_script.polling_due(self.at(7, 0).astimezone(timezone.utc)))
        self.assertTrue(main_script.polling_due(self.at(7, 4, 59)))
        self.assertFalse(main_script.polling_due(self.at(7, 5)))
        self.assertFalse(main_script.polling_due(self.at(7, 55)))

    def test_longer_interval_polls_on_divisible_panama_hours(self):
        with patch.object(main_script, 'POLL_INTERVAL_HOURS', 24):
            self.assertTrue(main_script.polling_due(self.at(0, 0)))
            self.assertFalse(main_script.polling_due(self.at(7, 0)))

    def test_timer_decides_once_and_passes_it_on(self):
        for due in (True, False):
            with self.subTest(due=due), \
                 patch.object(function_app, 'polling_due', return_value=due), \
                 patch.object(function_app, 'record_run'), \
                 patch.object(function_app, 'batch_process') as batch:
                function_app.main(MagicMock(past_due=False))
            batch.assert_called_once_with(poll=due)

    def test_timer_runs_every_five_minutes(self):
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'function_app', 'function.json')
        with open(path) as handle:
            self.assertEqual(json.load(handle)['bindings'][0]['schedule'], '0 */5 * * * *')
        self.assertEqual(main_script.POLL_WINDOW, timedelta(minutes=5))


class TestWebhookBatch(unittest.TestCase):
    setUp = TestBatchSafety.setUp
    snapshot = TestBatchSafety.snapshot

    def rider(self, athlete_id, **fields):
        token = dict(self.token, access_token=f'test-access-{athlete_id}',
                     refresh_token=f'test-refresh-{athlete_id}',
                     athlete={'id': athlete_id, 'firstname': f'Rider{athlete_id}', 'lastname': 'Test'})
        token.update(fields)
        return token

    def strava_ride(self, activity_id, athlete_id=1, **fields):
        ride = dict(self.ride, id=activity_id, athlete={'id': athlete_id})
        ride.update(fields)
        return ride

    def run_events(self, records, tokens=None, cache=None, activities=None, poll=False):
        """Run a batch with pending event records; `activities` maps ID -> Strava reply."""
        self.clients['load_tokens'].return_value = tokens or [self.rider(1)]
        self.cache = cache if cache is not None else {
            '__metadata__': {'last_full_refresh': self.now.isoformat()},
            '1': [main_script.activity_record(self.ride)],
        }
        self.clients['load_activities_cache'].return_value = self.cache
        container = self.clients['events_container_client']
        blobs = {f'webhook-events/{i:03d}.json': record for i, record in enumerate(records)}
        container.list_blobs.return_value = [types.SimpleNamespace(name=n) for n in blobs]
        container.download_blob.side_effect = lambda name: MagicMock(
            readall=MagicMock(return_value=json.dumps(blobs[name])))
        self.remove = self.enterContext(patch.object(main_script, 'remove_revoked_tokens'))
        activities = activities or {}

        def read(access_token, activity_id):
            reply = activities.get(activity_id)
            if isinstance(reply, Exception):
                raise reply
            return reply

        self.read = self.enterContext(patch.object(main_script, 'get_activity', side_effect=read))
        self.fetch = self.enterContext(patch.object(main_script, 'get_activities', return_value=[]))
        self.summary = main_script.batch_process(poll=poll)
        return sorted(call.args[0] for call in container.delete_blob.call_args_list)

    def event(self, activity_id=55, owner=1, aspect='create', **fields):
        record = {'object_type': 'activity', 'object_id': activity_id, 'aspect_type': aspect,
                  'owner_id': owner, 'event_time': int(self.now.timestamp()) - 60}
        record.update(fields)
        return record

    def rows(self):
        return {row['athlete_id']: row for row in self.snapshot()['data']}

    def test_no_events_and_no_poll_does_nothing(self):
        self.clients['events_container_client'].list_blobs.return_value = []
        main_script.batch_process(poll=False)
        self.clients['load_tokens'].assert_not_called()
        self.clients['cache_blob_client'].upload_blob.assert_not_called()

    def test_new_ride_is_published_without_polling(self):
        deleted = self.run_events([self.event()], activities={55: self.strava_ride(55, distance=5000)})
        self.fetch.assert_not_called()
        self.assertEqual(self.rows()['1']['activities'], 2)
        self.assertEqual(self.rows()['1']['distance'], 15.0)
        self.assertEqual(deleted, ['webhook-events/000.json'])
        self.assertEqual([a['id'] for a in self.cache['1']], [7, 55])

    def test_deleted_or_changed_ride_is_removed(self):
        replies = {'deleted': None, 'virtual': self.strava_ride(7, type='VirtualRide'),
                   'trainer': self.strava_ride(7, trainer=True),
                   'other athlete': self.strava_ride(7, athlete_id=2),
                   'last year': self.strava_ride(7, start_date_local='2025-12-31T07:00:00Z')}
        for label, reply in replies.items():
            with self.subTest(label):
                self.clients['cache_blob_client'].reset_mock()
                self.run_events([self.event(7, aspect='delete')], activities={7: reply})
                self.assertEqual(self.rows()['1']['activities'], 0)

    def test_forged_event_cannot_add_another_athletes_ride(self):
        self.run_events([self.event()], activities={55: self.strava_ride(55, athlete_id=2)})
        self.assertEqual(self.rows()['1']['activities'], 1)

    def test_repeated_events_read_each_activity_once(self):
        self.run_events([self.event(), self.event(aspect='update'), self.event()],
                        activities={55: self.strava_ride(55)})
        self.read.assert_called_once()

    def test_athletes_without_events_do_not_contact_strava(self):
        idle = self.rider(2, expires_at=0)
        cache = {'__metadata__': {'last_full_refresh': self.now.isoformat()},
                 '1': [], '2': [main_script.activity_record(self.ride)],
                 '__photos__': {'2': {'url': PHOTO, 'refreshed_at': '2020-01-01T00:00:00+00:00'}}}
        with patch.object(main_script, 'refresh_access_token') as refresh:
            self.run_events([self.event()], tokens=[self.rider(1), idle], cache=cache,
                            activities={55: self.strava_ride(55)})
        refresh.assert_not_called()
        self.fetch_profile.assert_called_once()  # athlete 1 only
        self.assertEqual(self.rows()['2']['activities'], 1)
        self.assertEqual(self.rows()['2']['photo_url'], PHOTO)

    def test_new_athlete_is_fetched_in_an_event_run(self):
        self.run_events([self.event()], tokens=[self.rider(1), self.rider(3)],
                        activities={55: self.strava_ride(55)})
        self.fetch.assert_called_once()
        self.assertEqual(self.fetch.call_args.args[0], 'test-access-3')
        self.assertEqual(self.cache['3'], [])

    def test_unknown_unreadable_or_old_events_are_discarded(self):
        old = self.event(event_time=int((self.now - timedelta(days=8)).timestamp()))
        with self.assertLogs(level='WARNING'):
            deleted = self.run_events([self.event(owner=99), None, old])
        self.read.assert_not_called()
        self.assertEqual(len(deleted), 3)

    def test_confirmed_deauthorization_removes_the_athlete(self):
        deauth = {'object_type': 'athlete', 'aspect_type': 'deauthorize', 'owner_id': 2,
                  'event_time': int(self.now.timestamp())}
        with patch.object(main_script, 'refresh_access_token',
                          side_effect=main_script.StravaAuthorizationRevoked('revoked')), \
             self.assertLogs(level='WARNING'):
            deleted = self.run_events([deauth], tokens=[self.rider(1), self.rider(2), self.rider(3)])
        self.remove.assert_called_once_with([('2', 'test-refresh-2')])
        self.assertNotIn('2', self.rows())
        self.assertEqual(len(deleted), 1)

    def test_unconfirmed_deauthorization_keeps_the_athlete(self):
        deauth = {'object_type': 'athlete', 'aspect_type': 'deauthorize', 'owner_id': 1,
                  'event_time': int(self.now.timestamp())}
        with patch.object(main_script, 'refresh_access_token',
                          return_value={'access_token': 'test-new', 'expires_at': 9999999999}) as refresh:
            deleted = self.run_events([deauth])
        refresh.assert_called_once_with('test-refresh-1')
        self.remove.assert_not_called()
        self.assertIn('1', self.rows())
        self.assertEqual(len(deleted), 1)

    def test_failed_event_is_kept_and_others_publish_without_freezing(self):
        self.now = datetime(2026, 12, 10, 15, tzinfo=timezone.utc)
        self.ride = dict(self.ride, start_date='2026-12-02T12:00:00Z',
                         start_date_local='2026-12-02T07:00:00Z')
        with self.assertLogs(level='ERROR'):
            deleted = self.run_events(
                [self.event(55), self.event(66, owner=2)],
                tokens=[self.rider(1), self.rider(2)],
                cache={'__metadata__': {'last_full_refresh': self.now.isoformat()}, '1': [], '2': []},
                activities={55: main_script.requests.HTTPError('500'),
                            66: self.strava_ride(66, athlete_id=2)})
        self.assertEqual(deleted, ['webhook-events/001.json'])
        self.assertEqual(self.rows()['2']['activities'], 1)
        self.assertNotIn('__challenges__', self.cache)
        self.assertNotIn('__winners__', self.cache)

    def test_rate_limit_stops_and_keeps_events(self):
        with self.assertRaises(main_script.StravaRateLimitError):
            self.run_events([self.event()], activities={55: main_script.StravaRateLimitError('429')})
        self.clients['events_container_client'].delete_blob.assert_not_called()
        self.clients['cache_blob_client'].upload_blob.assert_not_called()

    def test_events_apply_after_a_poll(self):
        deleted = self.run_events([self.event(7, aspect='delete')], poll=True, activities={7: None})
        self.fetch.assert_called_once()
        self.assertEqual(self.rows()['1']['activities'], 0)
        self.assertEqual(len(deleted), 1)

    def test_lookups_per_run_are_bounded(self):
        records = [self.event(activity_id) for activity_id in range(1, 104)]
        with patch.object(main_script, 'MAX_EVENT_LOOKUPS_PER_RUN', 100):
            deleted = self.run_events(records)
        self.assertEqual(self.read.call_count, 100)
        self.assertEqual(len(deleted), 100)


class TestGetActivity(unittest.TestCase):
    def setUp(self):
        self.session = self.enterContext(patch.object(main_script, 'session'))

    def reply(self, status, body=None):
        self.session.get.return_value = MagicMock(status_code=status, json=MagicMock(return_value=body))
        return main_script.get_activity('test-access', 55)

    def test_statuses(self):
        self.assertEqual(self.reply(200, {'id': 55}), {'id': 55})
        self.assertIsNone(self.reply(404))
        self.assertIsNone(self.reply(403))
        with self.assertRaises(main_script.StravaRateLimitError):
            self.reply(429)
        with self.assertRaises(main_script.StravaAccessTokenRejected):
            self.reply(401, {})
        with self.assertRaises(ValueError):
            self.reply(200, [])
        self.assertTrue(self.session.get.call_args.args[0].endswith('/activities/55'))


# Spec 014: run status for monitoring.
import logging
import run_status

status_adapter_spec = importlib.util.spec_from_file_location(
    'function_status_adapter',
    os.path.join(os.path.dirname(os.path.abspath(__file__)), 'function_status', '__init__.py'))
status_adapter = importlib.util.module_from_spec(status_adapter_spec)
status_adapter_spec.loader.exec_module(status_adapter)

STARTED = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)
SUMMARY = {'mode': 'events', 'athletes': 19, 'events_pending': 2, 'events_applied': 2,
           'events_discarded': 0, 'event_failures': 0, 'revoked': 0}


class TestRunStatus(unittest.TestCase):
    def test_success_records_counts_and_resets_failures(self):
        status = run_status.updated_status(
            {'consecutive_failures': 2, 'events_applied_total': 5}, STARTED, False, SUMMARY)
        self.assertEqual(status['last_run'], dict(SUMMARY, started_at=STARTED.isoformat(),
                                                  poll=False, ok=True))
        self.assertEqual(status['consecutive_failures'], 0)
        self.assertEqual(status['events_applied_total'], 7)
        self.assertEqual(status['last_event_applied_at'], STARTED.isoformat())
        self.assertNotIn('last_poll_success_at', status)
        polled = run_status.updated_status({}, STARTED, True, dict(SUMMARY, events_applied=0))
        self.assertEqual(polled['last_poll_success_at'], STARTED.isoformat())
        self.assertNotIn('last_event_applied_at', polled)

    def test_failure_keeps_only_a_category(self):
        error = RuntimeError("Leaderboard publication aborted because athlete processing "
                             "failed: 130559477")
        status = run_status.updated_status({'consecutive_failures': 1}, STARTED, True, error=error)
        self.assertEqual(status['consecutive_failures'], 2)
        self.assertEqual(status['last_error'], 'athlete_processing_failed')
        self.assertFalse(status['last_run']['ok'])
        self.assertNotIn('130559477', json.dumps(status))
        self.assertNotIn('last_success_at', status)

    def test_error_categories(self):
        cases = [(main_script.StravaRateLimitError('x'), 'strava_rate_limit'),
                 (RuntimeError('3 of 4 athletes appear revoked in one run; ...'), 'mass_revocation'),
                 (ValueError('athlete Ada'), 'ValueError')]
        for error, label in cases:
            self.assertEqual(run_status.error_category(error), label)

    def test_unknown_summary_fields_are_dropped(self):
        status = run_status.updated_status({}, STARTED, False, dict(SUMMARY, name='Ada'))
        self.assertNotIn('name', status['last_run'])

    def test_record_never_raises(self):
        client = MagicMock()
        client.download_blob.side_effect = RuntimeError('storage down')
        with patch.object(run_status, '_blob_client', client), self.assertLogs(level='ERROR'):
            run_status.record_run(STARTED, True, summary=SUMMARY)

    def test_record_reads_then_writes(self):
        client = MagicMock()
        client.download_blob.return_value.readall.return_value = json.dumps({'events_applied_total': 1})
        with patch.object(run_status, '_blob_client', client):
            run_status.record_run(STARTED, False, summary=SUMMARY)
        saved = json.loads(client.upload_blob.call_args.args[0])
        self.assertEqual(saved['events_applied_total'], 3)

    def test_missing_or_bad_blob_starts_empty(self):
        client = MagicMock()
        client.download_blob.side_effect = main_script.ResourceNotFoundError('missing')
        with patch.object(run_status, '_blob_client', client):
            self.assertEqual(run_status.load_status(), {})
        client.download_blob.side_effect = None
        client.download_blob.return_value.readall.return_value = b'[1]'
        with patch.object(run_status, '_blob_client', client):
            self.assertEqual(run_status.load_status(), {})

    def test_azure_sdk_request_logs_are_quiet(self):
        self.assertEqual(logging.getLogger('azure').level, logging.WARNING)


class TestTimerRecordsStatus(unittest.TestCase):
    def setUp(self):
        self.record = self.enterContext(patch.object(function_app, 'record_run'))
        self.enterContext(patch.object(function_app, 'polling_due', return_value=False))
        self.sleep = self.enterContext(patch.object(function_app.time, 'sleep'))

    def test_success_is_recorded_and_idle_runs_are_not(self):
        with patch.object(function_app, 'batch_process', return_value=SUMMARY):
            function_app.main(MagicMock(past_due=False))
        self.assertEqual(self.record.call_args.kwargs, {'summary': SUMMARY})
        self.record.reset_mock()
        with patch.object(function_app, 'batch_process', return_value=None):
            function_app.main(MagicMock(past_due=False))
        self.record.assert_not_called()

    def test_failure_is_recorded_once_after_the_last_attempt(self):
        error = RuntimeError('failed')
        with patch.object(function_app, 'batch_process', side_effect=error), \
             self.assertRaises(RuntimeError), self.assertLogs(level='ERROR'):
            function_app.main(MagicMock(past_due=False))
        self.record.assert_called_once()
        self.assertIs(self.record.call_args.kwargs['error'], error)

    def test_rate_limit_is_recorded_without_retry(self):
        error = main_script.StravaRateLimitError('429')
        with patch.object(function_app, 'batch_process', side_effect=error) as batch, \
             self.assertRaises(main_script.StravaRateLimitError), self.assertLogs(level='ERROR'):
            function_app.main(MagicMock(past_due=False))
        batch.assert_called_once()
        self.assertIs(self.record.call_args.kwargs['error'], error)


class TestStatusEndpoint(unittest.TestCase):
    def test_returns_the_status_with_server_time(self):
        request = func.HttpRequest('GET', '/api/status', body=b'')
        with patch.object(run_status, 'load_status', return_value={'consecutive_failures': 0}):
            response = status_adapter.main(request)
        body = json.loads(response.get_body())
        self.assertEqual(response.status_code, 200)
        self.assertEqual(body['consecutive_failures'], 0)
        self.assertIn('now', body)

    def test_storage_failure_is_503(self):
        with patch.object(run_status, 'load_status', side_effect=RuntimeError('down')), \
             self.assertLogs(level='ERROR'):
            response = status_adapter.main(func.HttpRequest('GET', '/api/status', body=b''))
        self.assertEqual(response.status_code, 503)


class TestBatchSummary(unittest.TestCase):
    setUp = TestBatchSafety.setUp

    def test_poll_and_event_runs_report_counts(self):
        with patch.object(main_script, 'get_activities', return_value=[self.ride]):
            summary = main_script.batch_process()
        self.assertEqual(summary, {'mode': 'full', 'athletes': 1, 'events_pending': 0,
                                   'events_applied': 0, 'events_discarded': 0,
                                   'event_failures': 0, 'revoked': 0})

    def test_idle_run_returns_none(self):
        self.assertIsNone(main_script.batch_process(poll=False))



class TestEventRunSummary(unittest.TestCase):
    setUp = TestBatchSafety.setUp
    snapshot = TestBatchSafety.snapshot
    rider = TestWebhookBatch.rider
    strava_ride = TestWebhookBatch.strava_ride
    run_events = TestWebhookBatch.run_events
    event = TestWebhookBatch.event

    def test_event_counts(self):
        self.run_events([self.event(), self.event(owner=99), self.event(66, owner=2)],
                        tokens=[self.rider(1), self.rider(2)],
                        activities={55: self.strava_ride(55),
                                    66: main_script.requests.HTTPError('500')})
        self.assertEqual(self.summary, {'mode': 'events', 'athletes': 2, 'events_pending': 3,
                                        'events_applied': 1, 'events_discarded': 1,
                                        'event_failures': 1, 'revoked': 0})
