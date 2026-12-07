"""Synthetic transport failures must never redispatch a provider request."""
import io
import json
from pathlib import Path
import tempfile
import time
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from infra.proxy import rpc_coordinator as coordinator


class RecoveryTests(unittest.TestCase):
    def test_response_upload_retry_and_restart_do_not_redispatch(self):
        with tempfile.TemporaryDirectory() as directory:
            prefix = coordinator.PREFIX + 'synthetic-rpc-test/'
            request_key = prefix + 'requests/00000.json'
            response_key = prefix + 'responses/00000.json'
            status_key = prefix + 'status.json'
            payload = json.dumps({'body': {'model': 'fixture', 'messages': []},
                                  'role': 'solver_task', 'run_id': 'synthetic-only'}).encode()
            objects = {request_key: payload}
            failures = [2]
            dispatches = []

            class Store:
                def object_exists(self, key):
                    return key in objects

                def get_object(self, key):
                    return io.BytesIO(objects[key])

                def put_object(self, key, data):
                    if key.startswith(prefix + 'responses/'):
                        if failures[0]:
                            failures[0] -= 1
                            raise coordinator.oss2.exceptions.RequestError(Exception('synthetic'))
                        objects[status_key] = b'{"terminal":true}'
                    objects[key] = data

            class Proxy:
                def __init__(self, *args, **kwargs):
                    self.lock = threading.RLock()
                    self.active_reservations = set()
                    self.reservation_upper_bound = 2000000
                    self.ledger = SimpleNamespace(budget=49000000, export=lambda: [])

                def dispatch(self, *args, **kwargs):
                    dispatches.append(1)
                    return {'choices': [{'message': {'content': 'fixture'}}]}

            plan = Path(directory) / 'plan.json'
            plan.write_text(json.dumps({'rpc_prefix': prefix, 'aliases': {}, 'status_key': status_key}))
            real_sleep = time.sleep
            with patch.object(coordinator, 'bucket', return_value=Store()), \
                 patch.object(coordinator, 'Proxy', Proxy), \
                 patch.object(coordinator, 'load_api', return_value=('fixture', 'fixture')), \
                 patch.object(coordinator.oss2, 'ObjectIterator',
                              side_effect=lambda *a, **k: [SimpleNamespace(key=k) for k in list(objects) if k.startswith(prefix+'requests/')]), \
                 patch.object(coordinator.time, 'sleep', side_effect=lambda s: real_sleep(.001)), \
                 patch('sys.argv', ['rpc', '--plan', str(plan), '--timeout', '10']):
                coordinator.main()
                self.assertEqual(len(dispatches), 1)
                self.assertTrue((plan.parent / 'coordinator/responses/00000.json').exists())
                # Emulate lost remote response followed by process restart.
                del objects[response_key]
                del objects[status_key]
                failures[0] = 1
                coordinator.main()
                self.assertEqual(len(dispatches), 1)
                self.assertEqual(json.loads(objects[response_key])['status'], 200)
                # A protocol stop preserves completed responses and rejects
                # only new dispatches, with an honest non-budget error.
                del objects[status_key]
                second_request = prefix + 'requests/00001.json'
                second_response = prefix + 'responses/00001.json'
                objects[second_request] = payload
                (plan.parent/'coordinator/dispatch_stop.json').write_text('{}')
                coordinator.main()
                self.assertEqual(len(dispatches), 1)
                self.assertEqual(json.loads(objects[response_key])['status'], 200)
                stopped = json.loads(objects[second_response])
                self.assertEqual(stopped['status'], 400)
                self.assertEqual(stopped['payload']['error']['code'], 'protocol_revision_stopped_before_dispatch')


if __name__ == '__main__':
    unittest.main()
