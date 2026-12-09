"""Parser for 'etcdctl member list -w json'."""

import json
from typing import List

from framework.exceptions.keyword_exception import KeywordException
from keywords.cloud_platform.system.kubernetes.object.etcd_member_object import EtcdMemberObject


class EtcdMemberListOutput:
    """Parsed etcd member list."""

    def __init__(self, etcdctl_output: List[str]) -> None:
        """Constructor.

        Args:
            etcdctl_output (List[str]): Output lines of the command.

        Raises:
            KeywordException: If no JSON result is present.
        """
        json_lines = [line.strip() for line in etcdctl_output if line.strip().startswith("{") and '"members"' in line]
        if not json_lines:
            raise KeywordException(f"No etcd member list in output: {etcdctl_output}")
        members = json.loads(json_lines[-1])["members"]
        # etcdctl omits isLearner when it is false
        self.members = [EtcdMemberObject(member.get("name", ""), member.get("clientURLs", []), member.get("isLearner", False)) for member in members]

    def get_members(self) -> List[EtcdMemberObject]:
        """Getter for all members.

        Returns:
            List[EtcdMemberObject]: All members.
        """
        return self.members

    def get_learners(self) -> List[EtcdMemberObject]:
        """Getter for the learner members.

        Returns:
            List[EtcdMemberObject]: Members that are learners.
        """
        return [member for member in self.members if member.is_learner()]

    def get_client_addresses(self) -> List[str]:
        """Getter for the client addresses of all members.

        Returns:
            List[str]: Sorted client addresses.
        """
        return sorted(address for member in self.members for address in member.get_client_addresses())

    def get_client_urls(self) -> List[str]:
        """Getter for the client URLs of all members.

        Returns:
            List[str]: Sorted client URLs.
        """
        return sorted(url for member in self.members for url in member.get_client_urls())
