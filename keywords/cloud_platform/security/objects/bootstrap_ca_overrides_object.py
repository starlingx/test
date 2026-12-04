"""CA overrides read from a bootstrap overrides file."""


class BootstrapCaOverridesObject:
    """Holds the base64 CA values from a bootstrap overrides file.

    The getters return secret material, so their callers pass the values only to
    keyword parameters whose names end in "secret"; the keyword log masks those.
    """

    def __init__(self, root_ca_cert_b64: str, local_ca_cert_b64: str, local_ca_key_b64: str):
        """Initialize the CA overrides.

        Args:
            root_ca_cert_b64 (str): Base64 root CA certificate ("" if absent).
            local_ca_cert_b64 (str): Base64 intermediate (local) CA certificate ("" if absent).
            local_ca_key_b64 (str): Base64 intermediate (local) CA private key ("" if absent).
        """
        self._root_ca_cert_b64 = root_ca_cert_b64
        self._local_ca_cert_b64 = local_ca_cert_b64
        self._local_ca_key_b64 = local_ca_key_b64

    def get_root_ca_cert_b64(self) -> str:
        """Get the base64 root CA certificate.

        Returns:
            str: The base64 value, or "" if absent.
        """
        return self._root_ca_cert_b64

    def get_local_ca_cert_b64(self) -> str:
        """Get the base64 intermediate (local) CA certificate.

        Returns:
            str: The base64 value, or "" if absent.
        """
        return self._local_ca_cert_b64

    def get_local_ca_key_b64(self) -> str:
        """Get the base64 intermediate (local) CA private key.

        Returns:
            str: The base64 value, or "" if absent.
        """
        return self._local_ca_key_b64

    def get_missing_values(self) -> list[str]:
        """Get the names of the CA values that are absent.

        Returns:
            list[str]: Any of "system_root_ca_cert", "system_local_ca_cert" and "system_local_ca_key" that are empty.
        """
        values = {"system_root_ca_cert": self._root_ca_cert_b64, "system_local_ca_cert": self._local_ca_cert_b64, "system_local_ca_key": self._local_ca_key_b64}
        return [name for name, value in values.items() if not value]

    def __str__(self) -> str:
        """Describe the overrides without exposing the values.

        Returns:
            str: Which values are present.
        """
        return f"BootstrapCaOverrides(root={bool(self._root_ca_cert_b64)}, local={bool(self._local_ca_cert_b64)}, key={bool(self._local_ca_key_b64)})"
