"""Typed IPsec application evidence."""

import copy
import json


class IPsecPolicyObject:
    """Identity and desired spec of a cluster-scoped policy."""

    def __init__(self, resource: dict):
        """Capture policy identity.

        Args:
            resource (dict): Kubernetes policy resource.
        """
        self.name = resource["metadata"]["name"]
        self.uid = resource["metadata"]["uid"]
        self.spec = copy.deepcopy(resource["spec"])

    def get_name(self) -> str:
        """Return the policy name.

        Returns:
            str: Resource name.
        """
        return self.name

    def get_uid(self) -> str:
        """Return the original resource UID.

        Returns:
            str: Kubernetes UID.
        """
        return self.uid

    def get_spec(self) -> dict:
        """Return an isolated copy of the desired policy specification.

        Returns:
            dict: Kubernetes API policy spec.
        """
        return copy.deepcopy(self.spec)

    def __eq__(self, other: object) -> bool:
        """Compare policy identity and desired state.

        Args:
            other (object): Object to compare with.

        Returns:
            bool: Whether name, UID and spec are identical.
        """
        if not isinstance(other, IPsecPolicyObject):
            return NotImplemented
        return (self.name, self.uid, self.spec) == (other.name, other.uid, other.spec)

    def __str__(self) -> str:
        """Describe the policy for validation and execution logs.

        Returns:
            str: Name, UID and desired spec.
        """
        return f"IPsecPolicy(name={self.name}, uid={self.uid}, spec={json.dumps(self.spec, sort_keys=True)})"
