import base64
import json
from typing import Optional

from framework.exceptions.keyword_exception import KeywordException


class EtcdGetOutput:
    """
    Class to parse the output of 'etcdctl get <key> -w json'

    Example of the output for an existing key:
        {"header":{"cluster_id":1,"member_id":2,"revision":10,"raft_term":3},"kvs":[{"key":"L2tleQ==","value":"dmFsdWU="}],"count":1}
    """

    def __init__(self, output: str):
        """
        Constructor

        Args:
            output (str): the output of the etcdctl command

        Raises:
            KeywordException: if the json document cannot be found or parsed in the output
        """
        json_start = output.find('{"header"')
        if json_start == -1:
            raise KeywordException(f"Could not find the etcdctl get json document in the output: {output}")

        # raw_decode stops at the end of the json document rather than requiring it to be the
        # whole string, because the ssh layer appends the shell prompt after the command output.
        try:
            self.document, _ = json.JSONDecoder().raw_decode(output[json_start:])
        except json.JSONDecodeError as exception:
            raise KeywordException(f"Could not parse the etcdctl get output: {exception}")

    def get_value(self) -> Optional[str]:
        """
        Getter for the value of the key

        Returns:
            Optional[str]: the value stored under the key, or None when the key does not exist
        """
        key_values = self.document.get("kvs", [])
        if not key_values:
            return None
        return base64.b64decode(key_values[0].get("value", "")).decode("utf-8")
