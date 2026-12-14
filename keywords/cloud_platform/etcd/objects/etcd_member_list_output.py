import json
from urllib.parse import urlparse

from framework.exceptions.keyword_exception import KeywordException
from keywords.cloud_platform.etcd.objects.etcd_cluster_host_addresses_object import EtcdClusterHostAddressesObject
from keywords.cloud_platform.etcd.objects.etcd_member_object import EtcdMemberObject
from keywords.network.ip_address_keywords import IPAddressKeywords

ETCD_FIXED_MEMBER_NAME_PREFIX = "fixed-"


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

    def get_fixed_member_hosts(self, cluster_host_addresses: EtcdClusterHostAddressesObject) -> dict[int, str]:
        """
        Gets the controller that hosts each fixed member

        Each controller runs one fixed member, which listens on the cluster-host unit address of that controller, so
        the controller is found by matching the client urls of the member with the unit addresses of each controller.

        Args:
            cluster_host_addresses (EtcdClusterHostAddressesObject): the cluster-host addresses of the system

        Returns:
            dict[int, str]: the host name of the controller, for each fixed member index
        """
        fixed_member_hosts: dict[int, str] = {}
        for member in self.etcd_members:
            if not member.get_name().startswith(ETCD_FIXED_MEMBER_NAME_PREFIX):
                continue
            fixed_index = int(member.get_name()[len(ETCD_FIXED_MEMBER_NAME_PREFIX) :])
            client_addresses = [IPAddressKeywords.normalize_ip_address(urlparse(url).hostname) for url in member.get_client_urls()]
            for host_name, unit_addresses in cluster_host_addresses.get_unit_addresses_by_host():
                if any(address in client_addresses for address in unit_addresses):
                    fixed_member_hosts[fixed_index] = host_name
        return fixed_member_hosts

    def get_fixed_member_host_name(self, fixed_index: int, cluster_host_addresses: EtcdClusterHostAddressesObject) -> str:
        """
        Gets the name of the controller that hosts the fixed member with the given index

        Args:
            fixed_index (int): the fixed member index, for example 1 for the member named 'fixed-1'
            cluster_host_addresses (EtcdClusterHostAddressesObject): the cluster-host addresses of the system

        Returns:
            str: the host name of the controller that hosts the fixed member

        Raises:
            KeywordException: if no controller hosts a fixed member with that index
        """
        fixed_member_hosts = self.get_fixed_member_hosts(cluster_host_addresses)
        if fixed_index not in fixed_member_hosts:
            raise KeywordException(f"No controller hosts the fixed etcd member {ETCD_FIXED_MEMBER_NAME_PREFIX}{fixed_index}, the fixed members are on {fixed_member_hosts}")
        return fixed_member_hosts[fixed_index]

    def get_fixed_member_index_for_host(self, host_name: str, cluster_host_addresses: EtcdClusterHostAddressesObject) -> int:
        """
        Gets the index of the fixed member that runs on the given controller

        Args:
            host_name (str): the name of the controller, for example 'controller-1'
            cluster_host_addresses (EtcdClusterHostAddressesObject): the cluster-host addresses of the system

        Returns:
            int: the fixed member index

        Raises:
            KeywordException: if no fixed member is hosted on the controller
        """
        fixed_member_hosts = self.get_fixed_member_hosts(cluster_host_addresses)
        fixed_indexes = [fixed_index for fixed_index, member_host in fixed_member_hosts.items() if member_host == host_name]
        if not fixed_indexes:
            raise KeywordException(f"No fixed etcd member is hosted on {host_name}, the fixed members are hosted on {fixed_member_hosts}")
        return fixed_indexes[0]
