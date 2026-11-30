"""Unit tests for the istio-cni config output."""

import unittest

from framework.exceptions.keyword_exception import KeywordException
from keywords.cloud_platform.upgrade.objects.istio_cni_config_output import IstioCniConfigOutput


class TestIstioCniConfigOutput(unittest.TestCase):
    """The output finds the JSON object in the raw 'cat' output and returns it compact."""

    def test_list_output_is_joined_and_compacted(self):
        """Lines from send are joined, and the config is returned as compact JSON."""
        output = IstioCniConfigOutput(["{\n", '  "cniVersion": "0.3.1",\n', '  "name": "istio-cni",\n', '  "type": "istio-cni"\n', "}\n"])
        self.assertEqual(output.get_compact_json(), '{"cniVersion":"0.3.1","name":"istio-cni","type":"istio-cni"}')
        self.assertEqual(output.get_config()["type"], "istio-cni")

    def test_text_around_the_object_is_ignored(self):
        """A banner before the object does not break the parse."""
        output = IstioCniConfigOutput('[sudo] password for sysadmin: {"name": "istio-cni"}')
        self.assertEqual(output.get_compact_json(), '{"name":"istio-cni"}')

    def test_output_without_an_object_raises(self):
        """An error message instead of the file content raises."""
        with self.assertRaises(KeywordException):
            IstioCniConfigOutput("cat: /etc/cni/net.d/istio-cni.conf: No such file or directory")

    def test_invalid_json_raises_with_the_decode_error_chained(self):
        """Broken JSON raises, and the JSON decode error is kept as the cause."""
        with self.assertRaises(KeywordException) as raised:
            IstioCniConfigOutput('{"name": "istio-cni",}')
        self.assertIsInstance(raised.exception.__cause__, ValueError)


if __name__ == "__main__":
    unittest.main()
