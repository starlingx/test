"""Istio CNI config output."""

import json
from typing import List, Union

from framework.exceptions.keyword_exception import KeywordException


class IstioCniConfigOutput:
    """
    Parses the output of 'cat' on the istio-cni plugin config written on the host.

    The command output can carry text around the JSON object (for example a sudo banner), so the
    object is located between the first '{' and the last '}' before it is parsed.
    """

    def __init__(self, cat_output: Union[List[str], str]):
        """
        Initialize and parse the istio-cni config output.

        Args:
            cat_output (Union[List[str], str]): raw output of 'cat' on the istio-cni config file.

        Raises:
            KeywordException: if the output has no JSON object, or the object is not valid JSON.
        """
        text = "".join(cat_output) if isinstance(cat_output, list) else str(cat_output)
        start, end = text.find("{"), text.rfind("}")
        if start < 0 or end < start:
            raise KeywordException("the output has no JSON object")
        try:
            self.config = json.loads(text[start : end + 1])
        except ValueError as error:
            raise KeywordException(f"the output is not valid JSON: {error}") from error

    def get_config(self) -> dict:
        """
        Get the parsed istio-cni config.

        Returns:
            dict: the istio-cni config.
        """
        return self.config

    def get_compact_json(self) -> str:
        """
        Get the istio-cni config as compact JSON, as a NetworkAttachmentDefinition spec.config needs it.

        Returns:
            str: the istio-cni config as compact JSON.
        """
        return json.dumps(self.config, separators=(",", ":"))
