import json

from framework.exceptions.keyword_exception import KeywordException


class EtcdDeleteOutput:
    """
    Class to parse the output of 'etcdctl del <key> -w json'

    Example of the output when one key was deleted:
        {"header":{"cluster_id":1,"member_id":2,"revision":11,"raft_term":3},"deleted":1}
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
            raise KeywordException(f"Could not find the etcdctl del json document in the output: {output}")

        # raw_decode stops at the end of the json document rather than requiring it to be the
        # whole string, because the ssh layer appends the shell prompt after the command output.
        try:
            self.document, _ = json.JSONDecoder().raw_decode(output[json_start:])
        except json.JSONDecodeError as exception:
            raise KeywordException(f"Could not parse the etcdctl del output: {exception}")

    def get_deleted_count(self) -> int:
        """
        Getter for the number of deleted keys

        Returns:
            int: the number of deleted keys, 0 when the key did not exist
        """
        # etcdctl leaves the field out of the json document when no key was deleted.
        return self.document.get("deleted", 0)
