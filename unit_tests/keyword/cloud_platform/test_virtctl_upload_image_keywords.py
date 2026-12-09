"""Unit tests for VirtctlKeywords.upload_image_from_server_to_datavolume.

The keyword composes existing keywords (rsync from the image server, CDI upload proxy
lookup, virtctl image-upload, local file delete); these tests check the calls it makes
and that an unset image-server option fails before anything is copied.
"""

from unittest.mock import MagicMock, NonCallableMagicMock, call, patch

import pytest

from framework.ssh.ssh_connection import SSHConnection
from keywords.cloud_platform.virtctl.virtctl_keywords import VirtctlKeywords

MODULE = "keywords.cloud_platform.virtctl.virtctl_keywords"
UPLOAD_ARGS = {
    "image_label": "jammy",
    "image_server_path": "/images/jammy-server-cloudimg-amd64.img",
    "local_dir": "/home/sysadmin/kubevirt",
    "pvc_name": "jammy-vm-dv-disk",
    "pvc_size": "100Gi",
    "access_mode": "ReadWriteOnce",
    "namespace": "default",
    "uploadproxy_namespace": "cdi",
}


def build_app_config(server: str = "image-server", user: str = "user", password: str = "secret") -> MagicMock:
    """Build an app config mock exposing the KubeVirt image-server getters.

    Args:
        server (str): Value returned for kubevirt_image_server.
        user (str): Value returned for kubevirt_image_server_username.
        password (str): Value returned for kubevirt_image_server_password.

    Returns:
        MagicMock: The app config mock.
    """
    app_config = MagicMock()
    app_config.get_kubevirt_image_server.return_value = server
    app_config.get_kubevirt_image_server_username.return_value = user
    app_config.get_kubevirt_image_server_password.return_value = password
    return app_config


@patch("framework.validation.validation.get_logger")
@patch(f"{MODULE}.get_logger")
@patch("keywords.base_keyword.get_logger")
def test_upload_image_from_server_to_datavolume(mock_base_logger, mock_logger, mock_validation_logger) -> None:
    """Copies the image, uploads it through the CDI upload proxy, then deletes the local copy."""
    ssh_connection = NonCallableMagicMock(spec=SSHConnection)
    keywords = VirtctlKeywords(ssh_connection)
    order = MagicMock()
    with patch(f"{MODULE}.ConfigurationManager.get_app_config", return_value=build_app_config()), patch(f"{MODULE}.FileKeywords") as file_keywords, patch(f"{MODULE}.KubectlGetServiceKeywords") as service_keywords, patch.object(VirtctlKeywords, "image_upload", order.image_upload):
        file_keywords.return_value.rsync_from_remote_server = order.rsync
        file_keywords.return_value.delete_file = order.delete_file
        service_keywords.return_value.get_service_endpoint = order.endpoint
        order.endpoint.return_value = "10.0.0.5:443"
        order.image_upload.return_value = "Processing completed successfully"
        keywords.upload_image_from_server_to_datavolume(**UPLOAD_ARGS)

    image_file = "/home/sysadmin/kubevirt/jammy-server-cloudimg-amd64.img"
    assert order.method_calls == [
        call.rsync(remote_server="image-server", remote_user="user", remote_password="secret", remote_path="/images/jammy-server-cloudimg-amd64.img", local_dest_path=image_file, command_timeout=1200),
        call.endpoint("cdi-uploadproxy", namespace="cdi"),
        call.image_upload(image_path=image_file, pvc_name="jammy-vm-dv-disk", pvc_size="100Gi", uploadproxy_url="https://10.0.0.5:443", insecure=True, access_mode="ReadWriteOnce", namespace="default", no_create=True, command_timeout=1200),
        call.delete_file(image_file),
    ]


@pytest.mark.parametrize("unset_option", ["kubevirt_image_server", "kubevirt_image_server_username", "kubevirt_image_server_password"])
@patch("framework.validation.validation.get_logger")
@patch(f"{MODULE}.get_logger")
@patch("keywords.base_keyword.get_logger")
def test_upload_image_fails_on_unset_option(mock_base_logger, mock_logger, mock_validation_logger, unset_option: str) -> None:
    """An unset image-server option fails the validation before anything is copied."""
    values = {"server": "image-server", "user": "user", "password": "secret"}
    values[{"kubevirt_image_server": "server", "kubevirt_image_server_username": "user", "kubevirt_image_server_password": "password"}[unset_option]] = ""
    keywords = VirtctlKeywords(NonCallableMagicMock(spec=SSHConnection))
    with patch(f"{MODULE}.ConfigurationManager.get_app_config", return_value=build_app_config(**values)), patch(f"{MODULE}.FileKeywords") as file_keywords:
        with pytest.raises(Exception, match="Validation Failed"):
            keywords.upload_image_from_server_to_datavolume(**UPLOAD_ARGS)
    file_keywords.return_value.rsync_from_remote_server.assert_not_called()


@pytest.mark.parametrize(
    "failure",
    ["rsync fails", "upload raises", "upload output not successful"],
)
@patch("framework.validation.validation.get_logger")
@patch(f"{MODULE}.get_logger")
@patch("keywords.base_keyword.get_logger")
def test_upload_image_deletes_copy_when_copy_or_upload_fails(mock_base_logger: MagicMock, mock_logger: MagicMock, mock_validation_logger: MagicMock, failure: str) -> None:
    """The local image copy is deleted even when the copy, the upload or its check fails."""
    keywords = VirtctlKeywords(NonCallableMagicMock(spec=SSHConnection))
    with patch(f"{MODULE}.ConfigurationManager.get_app_config", return_value=build_app_config()), patch(f"{MODULE}.FileKeywords") as file_keywords, patch(f"{MODULE}.KubectlGetServiceKeywords") as service_keywords, patch.object(VirtctlKeywords, "image_upload") as image_upload:
        service_keywords.return_value.get_service_endpoint.return_value = "10.0.0.5:443"
        if failure == "rsync fails":
            file_keywords.return_value.rsync_from_remote_server.side_effect = AssertionError("Return code was 23")
        elif failure == "upload raises":
            image_upload.side_effect = AssertionError("Return code was 1")
        else:
            image_upload.return_value = "upload failed: connection refused"
        with pytest.raises(Exception):
            keywords.upload_image_from_server_to_datavolume(**UPLOAD_ARGS)

    file_keywords.return_value.delete_file.assert_called_once_with("/home/sysadmin/kubevirt/jammy-server-cloudimg-amd64.img")
