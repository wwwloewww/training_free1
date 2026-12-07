"""Do not omit untagged cutoff costs or require new fields in legacy rows."""
import unittest
from experiments.round1_hyperagents.audit_rev2 import rev2_events, usage


class CostWindowTests(unittest.TestCase):
    def test_legacy_metadata_and_real_cutoff_are_accounted_without_releasing_unknowns(self):
        old={'run_id':'original-probe','state':'pending','reserved':2000000}
        first={'run_id':'stage1a-rev2-stream-probe','state':'pending','reserved':1200000}
        cutoff={'run_id':'cutoff-real-measure','state':'settled','reserved':2000000,
                'used':18,'usage':{'prompt_tokens':17,'completion_tokens':1,'total_tokens':18}}
        selected=rev2_events([old,first,cutoff])
        report=usage(selected)
        self.assertEqual(report['confirmed_total_tokens'],18)
        self.assertEqual(report['unknown_reserved_tokens'],1200000)
        self.assertEqual(usage([old]+selected)['unknown_reserved_tokens'],3200000)
        self.assertNotIn('timestamp_utc',old)

    def test_missing_cache_telemetry_is_unknown_instead_of_zero(self):
        known={'state':'settled','used':12,'cached_tokens':8,
               'usage':{'prompt_tokens':10,'completion_tokens':2,'total_tokens':12}}
        missing={'state':'settled','used':6,
                 'usage':{'prompt_tokens':5,'completion_tokens':1,'total_tokens':6}}
        report=usage([known,missing])
        self.assertIsNone(report['cache_hit_rate'])
        self.assertEqual(report['observed_cache_hit_rate'],.8)
        self.assertEqual(report['cache_telemetry_request_coverage'],.5)
        self.assertEqual(report['cache_telemetry_unknown_requests'],1)
