import json

from framework.exceptions.keyword_exception import KeywordException
from keywords.cloud_platform.etcd.objects.etcd_member_object import EtcdMemberObject


class EtcdMemberListOutput:
    """
    Class to parse the output of 'etcdctl member list -w json'
    """

    def __init__(self, etcdctl_output: str | list[str]):
        """
        Constructor

        Args:
            etcdctl_output (str | list[str]): the raw output of the etcdctl command

        Raises:
            KeywordException: if the output cannot be parsed as the expected json document
        """
        output_text = etcdctl_output if isinstance(etcdctl_output, str) else "".join(etcdctl_output)

        # etcdctl writes its client side warnings on the same stream in some versions, so the
        # json document is located rather than assuming that it starts at the first character.
        json_start = output_text.find('{"header"')
        if json_start == -1:
            raise KeywordException(f"Could not find the member list json document in the etcdctl output: {output_text}")

        # raw_decode stops at the end of the json document rather than requiring it to be the
        # whole string, because the ssh layer appends the shell prompt after the command output.
        try:
            member_list_dict, _ = json.JSONDecoder().raw_decode(output_text[json_start:])
        except json.JSONDecodeError as exception:
            raise KeywordException(f"Could not parse the etcdctl member list output: {exception}")

        self.etcd_members: list[EtcdMemberObject] = []
        for member_dict in member_list_dict.get("members", []):
            self.etcd_members.append(
                EtcdMemberObject(
                    member_id=format(member_dict.get("ID", 0), "x"),
                    name=member_dict.get("name", ""),
                    peer_urls=member_dict.get("peerURLs", []),
                    client_urls=member_dict.get("clientURLs", []),
                    is_learner=member_dict.get("isLearner", False),
                )
            )

    def get_members(self) -> list[EtcdMemberObject]:
        """
        Getter for all the members of the cluster

        Returns:
            list[EtcdMemberObject]: every member reported by etcd, started or not
        """
        return self.etcd_members

    def get_member_names(self) -> list[str]:
        """
        Getter for the names of the members of the cluster

        Returns:
            list[str]: the name of every member reported by etcd
        """
        return [member.get_name() for member in self.etcd_members]

    def get_member(self, member_name: str) -> EtcdMemberObject:
        """
        Gets the member with the given name

        Args:
            member_name (str): the name of the member

        Returns:
            EtcdMemberObject: the member with the given name

        Raises:
            KeywordException: if no member with the given name exists
        """
        members = list(filter(lambda member: member.get_name() == member_name, self.etcd_members))
        if not members:
            raise KeywordException(f"No etcd member named {member_name} was found, the members are {self.get_member_names()}")
        return members[0]

    def get_started_members(self) -> list[EtcdMemberObject]:
        """
        Getter for the members that have started

        Returns:
            list[EtcdMemberObject]: every member that has started
        """
        return list(filter(lambda member: member.is_started(), self.etcd_members))

    def get_voting_member_count(self) -> int:
        """
        Gets the number of voting members of the cluster

        Learners do not vote, so they do not count towards the quorum.

        Returns:
            int: the number of voting members
        """
        return len(list(filter(lambda member: not member.is_member_learner(), self.etcd_members)))
