"""Snapshot of the platform certificates on one system."""


class PlatformCertificateSnapshotObject:
    """Holds the system-local-ca serial and the platform leaf certificate serials of one system.

    A snapshot is taken before and after a CA rotation so a test can compare the two.
    """

    def __init__(self, system_name: str, ca_serial: str, leaf_serials: dict[str, str]):
        """Initialize the snapshot.

        Args:
            system_name (str): "localhost" for the system the playbook runs on, or a subcloud name.
            ca_serial (str): Serial of the installed system-local-ca certificate.
            leaf_serials (dict[str, str]): Leaf name to serial, for every leaf present on the system.
        """
        self._system_name = system_name
        self._ca_serial = ca_serial
        self._leaf_serials = leaf_serials

    def get_system_name(self) -> str:
        """Get the name of the system this snapshot was taken on.

        Returns:
            str: "localhost" or a subcloud name.
        """
        return self._system_name

    def get_ca_serial(self) -> str:
        """Get the serial of the installed system-local-ca certificate.

        Returns:
            str: The CA serial.
        """
        return self._ca_serial

    def get_leaf_names(self) -> list[str]:
        """Get the names of the leaf certificates in this snapshot.

        Returns:
            list[str]: Leaf names, for example "system-openbao-local-certificate" or "ipsec:controller-0".
        """
        return sorted(self._leaf_serials)

    def get_leaf_serial(self, leaf_name: str) -> str:
        """Get the serial of a leaf certificate.

        Args:
            leaf_name (str): Leaf name from get_leaf_names.

        Returns:
            str: The leaf serial, or "" if the leaf is not in this snapshot.
        """
        return self._leaf_serials.get(leaf_name, "")

    def get_unchanged_leaves(self, other: "PlatformCertificateSnapshotObject") -> list[str]:
        """Get the leaves that have the same serial in this snapshot and another one.

        Leaves missing from the other snapshot count as unchanged, so a leaf that
        disappeared after a rotation is reported.

        Args:
            other (PlatformCertificateSnapshotObject): Snapshot to compare with.

        Returns:
            list[str]: Names of the leaves whose serial did not change.
        """
        return [leaf for leaf in self.get_leaf_names() if other.get_leaf_serial(leaf) in ("", self.get_leaf_serial(leaf))]

    def __str__(self) -> str:
        """Describe the snapshot for logs.

        Returns:
            str: The system name, CA serial and leaf serials.
        """
        return f"{self._system_name}: ca={self._ca_serial} leaves={self._leaf_serials}"
