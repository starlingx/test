class EtcdMemberObject:
    """
    Class to hold the attributes of a single member of the etcd cluster
    """

    def __init__(self, member_id: str, name: str, peer_urls: list[str], client_urls: list[str], is_learner: bool = False):
        """
        Constructor

        Args:
            member_id (str): the hexadecimal id of the member
            name (str): the name of the member, for example 'fixed-0' or 'controller'
            peer_urls (list[str]): the urls used by the member to talk to the other members
            client_urls (list[str]): the urls used by the clients to talk to the member
            is_learner (bool): True when the member is a learner rather than a voting member
        """
        self.member_id = member_id
        self.name = name
        self.peer_urls = peer_urls
        self.client_urls = client_urls
        self.is_learner = is_learner

    def get_member_id(self) -> str:
        """
        Getter for the member id

        Returns:
            str: the hexadecimal id of the member
        """
        return self.member_id

    def get_name(self) -> str:
        """
        Getter for the member name

        Returns:
            str: the name of the member
        """
        return self.name

    def get_peer_urls(self) -> list[str]:
        """
        Getter for the peer urls

        Returns:
            list[str]: the peer urls of the member
        """
        return self.peer_urls

    def get_client_urls(self) -> list[str]:
        """
        Getter for the client urls

        Returns:
            list[str]: the client urls of the member
        """
        return self.client_urls

    def is_member_learner(self) -> bool:
        """
        Getter for the learner flag

        Returns:
            bool: True when the member is a learner rather than a voting member
        """
        return self.is_learner

    def is_started(self) -> bool:
        """
        Indicates whether the member has started

        A member that has been added to the cluster but has never come up is reported by etcd
        without a name and without client urls, so those two fields are what tell a started
        member apart from an unstarted one.

        Returns:
            bool: True when the member has started
        """
        return bool(self.name) and bool(self.client_urls)

    def to_log_string(self) -> str:
        """
        Builds a single line representation of the member for logging

        Returns:
            str: the loggable representation of the member
        """
        return f"id={self.member_id} name={self.name} client_urls={self.client_urls} is_learner={self.is_learner}"

    def __str__(self) -> str:
        """
        Returns the human-readable representation of the member

        Returns:
            str: the loggable representation of the member
        """
        return self.to_log_string()
