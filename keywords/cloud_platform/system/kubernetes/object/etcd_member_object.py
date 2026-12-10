"""Object for one etcd cluster member."""

from typing import List
from urllib.parse import urlparse


class EtcdMemberObject:
    """One member reported by 'etcdctl member list'."""

    def __init__(self, name: str, client_urls: List[str], is_learner: bool) -> None:
        """Constructor.

        Args:
            name (str): Member name.
            client_urls (List[str]): Client URLs of the member.
            is_learner (bool): True if the member does not vote yet.
        """
        self.name = name
        self.client_urls = client_urls
        self.learner = is_learner

    def get_name(self) -> str:
        """Getter for the member name.

        Returns:
            str: Member name.
        """
        return self.name

    def get_client_urls(self) -> List[str]:
        """Getter for the client URLs.

        Returns:
            List[str]: Client URLs.
        """
        return self.client_urls

    def get_client_addresses(self) -> List[str]:
        """Getter for the addresses used in the client URLs.

        Returns:
            List[str]: Addresses without scheme, port or brackets.
        """
        return [urlparse(url).hostname for url in self.client_urls]

    def is_learner(self) -> bool:
        """Check whether the member is a learner.

        Returns:
            bool: True if the member is a learner.
        """
        return self.learner

    def __str__(self) -> str:
        """Return a readable representation.

        Returns:
            str: Name, client URLs and learner flag.
        """
        return f"{self.name} {self.client_urls} learner={self.learner}"
