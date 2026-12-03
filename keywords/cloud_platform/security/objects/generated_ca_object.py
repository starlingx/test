"""A root and intermediate CA generated on a controller for a rotation test."""

from keywords.cloud_platform.security.objects.bootstrap_ca_overrides_object import BootstrapCaOverridesObject


class GeneratedCaObject(BootstrapCaOverridesObject):
    """Holds a generated CA's base64 values, its work directory and the intermediate CA common name."""

    def __init__(self, root_ca_cert_b64: str, local_ca_cert_b64: str, local_ca_key_b64: str, work_dir: str, local_ca_common_name: str):
        """Initialize the generated CA.

        Args:
            root_ca_cert_b64 (str): Base64 root CA certificate.
            local_ca_cert_b64 (str): Base64 intermediate (local) CA certificate.
            local_ca_key_b64 (str): Base64 intermediate (local) CA private key.
            work_dir (str): Directory on the controller holding the generated files.
            local_ca_common_name (str): Common name of the intermediate CA.
        """
        super().__init__(root_ca_cert_b64, local_ca_cert_b64, local_ca_key_b64)
        self._work_dir = work_dir
        self._local_ca_common_name = local_ca_common_name

    def get_work_dir(self) -> str:
        """Get the directory on the controller holding the generated files.

        Returns:
            str: The work directory.
        """
        return self._work_dir

    def get_local_ca_common_name(self) -> str:
        """Get the common name of the intermediate CA.

        Returns:
            str: The intermediate CA common name.
        """
        return self._local_ca_common_name
