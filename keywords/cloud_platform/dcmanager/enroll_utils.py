from framework.validation.validation import validate_equals
from keywords.cloud_platform.ssh.lab_connection_keywords import LabConnectionKeywords
from keywords.files.file_keywords import FileKeywords

# Flag the factory install writes on the subcloud once it has finished.
FACTORY_INSTALL_COMPLETE_FLAG = "/var/lib/factory-install/complete"


def is_factory_install_complete(subcloud_name: str) -> bool:
    """Check whether a subcloud finished its factory install.

    The subcloud is reached through its factory IP and credentials, since it is not
    enrolled yet.

    Args:
        subcloud_name (str): Name of the subcloud in the lab configuration.

    Returns:
        bool: True if the factory install completion flag exists on the subcloud.
    """
    subcloud_factory_ssh = LabConnectionKeywords().get_subcloud_factory_ssh(subcloud_name)
    return FileKeywords(subcloud_factory_ssh).file_exists(FACTORY_INSTALL_COMPLETE_FLAG)


def validate_factory_install_complete(subcloud_name: str) -> None:
    """Validate that a subcloud finished its factory install and can be enrolled.

    Args:
        subcloud_name (str): Name of the subcloud in the lab configuration.
    """
    validate_equals(is_factory_install_complete(subcloud_name), True, f"{subcloud_name} completed the factory install")
