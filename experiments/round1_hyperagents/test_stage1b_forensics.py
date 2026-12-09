"""Synthetic tests for offline parsing and conditional counting; no actors/API."""
import os
from pathlib import Path
import unittest
from .stage1b_forensics import fisher, guard, parse_tool_line


class OfflineForensicsTests(unittest.TestCase):
    def test_official_unescaped_output_preserves_quotes_newlines_and_nested_tags(self):
        value = 'line one\n"quotes" and <json>{"nested": true}</json>\nlast'
        raw = '<json>\n {\n "tool_name": "bash",\n "tool_input": {\'command\': \'echo ok\'},\n "tool_output": "' + value + '"\n }\n </json>'
        result, style = parse_tool_line('Tool output: ' + repr(raw))
        self.assertEqual(result['tool_output'], value)
        self.assertEqual(result['tool_input'], {'command': 'echo ok'})
        self.assertEqual(style, 'official_unescaped_envelope')

    def test_logged_expression_cannot_execute_a_command(self):
        with self.assertRaises((ValueError, SyntaxError)):
            parse_tool_line('Tool output: __import__("os").system("false")')

    def test_known_exact_table_and_symmetry(self):
        expected = 0.0027594561852200836
        self.assertAlmostEqual(fisher([[1, 9], [11, 3]]), expected)
        self.assertAlmostEqual(fisher([[9, 1], [3, 11]]), expected)
        self.assertAlmostEqual(fisher([[11, 3], [1, 9]]), expected)
        self.assertEqual(fisher([[0, 3], [0, 4], [0, 2]]), 1)

    def test_write_guard_rejects_frozen_paths_and_append_flags(self):
        with self.assertRaises(RuntimeError):
            guard('open', (str(Path.cwd() / 'work/frozen-ledger.sqlite'), None, os.O_APPEND))
        with self.assertRaises(RuntimeError):
            guard('open', (str(Path.cwd() / 'results/round1/stage1b_source/audit.json'), 'w', os.O_RDONLY))
        guard('open', (str(Path.cwd() / 'work/frozen-ledger.sqlite'), 'r', os.O_RDONLY))

    def test_subprocess_guard_prevents_actor_launch(self):
        with self.assertRaises(RuntimeError):
            guard('subprocess.Popen', ('python', ['python', 'meta_agent.py'], None, None))


if __name__ == '__main__':
    unittest.main()
