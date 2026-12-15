"""Typed IPsec application evidence."""

import json

from keywords.cloud_platform.applications.object.ipsec_policy_object import IPsecPolicyObject


class IPsecPolicyListOutput:
    """Parse a checked Kubernetes policy list."""

    def __init__(self, content: str):
        """Parse policy records.

        Args:
            content (str): JSON list response.
        """
        self.policies = [IPsecPolicyObject(item) for item in json.loads(content)["items"]]

    def get_policies(self) -> list[IPsecPolicyObject]:
        """Return captured policy objects.

        Returns:
            list[IPsecPolicyObject]: Policy records.
        """
        return list(self.policies)

    def get_policy_names(self) -> tuple[str, ...]:
        """Return the names of all policies.

        Returns:
            tuple[str, ...]: Policy resource names.
        """
        return tuple(policy.get_name() for policy in self.policies)

    def __eq__(self, other: object) -> bool:
        """Compare two policy lists regardless of listing order.

        Args:
            other (object): Object to compare with.

        Returns:
            bool: Whether both lists hold identical policies.
        """
        if not isinstance(other, IPsecPolicyListOutput):
            return NotImplemented
        return {policy.get_name(): policy for policy in self.policies} == {policy.get_name(): policy for policy in other.policies}

    def __str__(self) -> str:
        """Describe every policy for validation and execution logs.

        Returns:
            str: One entry per policy, ordered by name.
        """
        return "[" + ", ".join(str(policy) for policy in sorted(self.policies, key=lambda policy: policy.get_name())) + "]"
