import os
import json
import unittest
from unittest.mock import patch

# Helper function similar to the parsing logic inside bot.py
def parse_mappings(map_str: str) -> dict:
    try:
        parsed_map = json.loads(map_str)
        return {int(k): int(v) for k, v in parsed_map.items()}
    except Exception:
        return {}

class TestConfigParsing(unittest.TestCase):
    def test_empty_mapping(self):
        self.assertEqual(parse_mappings("{}"), {})
        self.assertEqual(parse_mappings(""), {})

    def test_valid_mapping(self):
        input_str = '{"-100123456789": -100987654321}'
        expected = {-100123456789: -100987654321}
        self.assertEqual(parse_mappings(input_str), expected)

    def test_multiple_mappings(self):
        input_str = '{"-1001": -1002, "-1003": -1004}'
        expected = {-1001: -1002, -1003: -1004}
        self.assertEqual(parse_mappings(input_str), expected)

    def test_invalid_json(self):
        self.assertEqual(parse_mappings("{invalid}"), {})

    def test_non_integer_keys_values(self):
        # Even if input contains numeric-looking strings or is converted to int
        input_str = '{"not_a_number": "also_not"}'
        self.assertEqual(parse_mappings(input_str), {})

if __name__ == "__main__":
    unittest.main()
