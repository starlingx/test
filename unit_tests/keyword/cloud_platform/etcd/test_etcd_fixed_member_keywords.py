"""Unit tests for finding the controller that hosts a fixed etcd member."""

from unittest.mock import MagicMock, NonCallableMagicMock, patch

import pytest

from framework.exceptions.keyword_exception import KeywordException
from framework.ssh.ssh_connection import SSHConnection
from keywords.cloud_platform.etcd.etcd_fixed_member_keywords import EtcdFixedMemberKeywords
from keywords.cloud_platform.etcd.objects.etcd_cluster_host_addresses_object import EtcdClusterHostAddressesObject
from keywords.cloud_platform.etcd.objects.etcd_member_list_output import EtcdMemberListOutput

MEMBER_LIST = '{"header":{"revision":1},"members":[{"ID":1,"name":"fixed-0","clientURLs":["https://192.168.206.2:2379"]},{"ID":2,"name":"fixed-1","clientURLs":["https://192.168.206.3:2379"]},{"ID":3,"name":"floating","clientURLs":["https://192.168.206.1:2379"]}]}'
ADDRESSES = EtcdClusterHostAddressesObject(["192.168.206.1"], ["192.168.206.2"], ["192.168.206.3"])


def build_keywords(member_list: str = MEMBER_LIST) -> tuple[EtcdFixedMemberKeywords, EtcdMemberListOutput]:
    """Build fixed member keywords whose member list and addresses are mocked.

    Args:
        member_list (str): the json output of 'etcdctl member list'.

    Returns:
        tuple[EtcdFixedMemberKeywords, EtcdMemberListOutput]: the keywords under test and the parsed member list.
    """
    return EtcdFixedMemberKeywords(NonCallableMagicMock(spec=SSHConnection)), EtcdMemberListOutput(member_list)


@patch("keywords.cloud_platform.etcd.etcd_fixed_member_keywords.get_logger")
@patch("keywords.base_keyword.get_logger")
@patch("keywords.cloud_platform.etcd.etcd_fixed_member_keywords.EtcdAddressKeywords")
@patch("keywords.cloud_platform.etcd.etcd_fixed_member_keywords.EtcdKeywords")
def test_host_of_each_fixed_member_is_found_from_the_member_list(mock_etcd, mock_address, mock_base_logger, mock_logger):
    """The controller whose unit address is the client url of a fixed member hosts that member."""
    keywords, member_list = build_keywords()
    mock_etcd.return_value.get_member_list.return_value = member_list
    mock_address.return_value.get_cluster_host_addresses.return_value = ADDRESSES

    assert keywords.get_fixed_member_host_name(0) == "controller-0"
    assert keywords.get_fixed_member_host_name(1) == "controller-1"


@patch("keywords.cloud_platform.etcd.etcd_fixed_member_keywords.get_logger")
@patch("keywords.base_keyword.get_logger")
@patch("keywords.cloud_platform.etcd.etcd_fixed_member_keywords.EtcdAddressKeywords")
@patch("keywords.cloud_platform.etcd.etcd_fixed_member_keywords.EtcdKeywords")
def test_hosts_are_kept_after_the_first_lookup(mock_etcd, mock_address, mock_base_logger, mock_logger):
    """The member list is read once, so the lookup still works after the cluster lost its quorum."""
    keywords, member_list = build_keywords()
    mock_etcd.return_value.get_member_list.return_value = member_list
    mock_address.return_value.get_cluster_host_addresses.return_value = ADDRESSES

    keywords.get_fixed_member_host_name(0)
    mock_etcd.return_value.get_member_list.side_effect = KeywordException("quorum lost")

    assert keywords.get_fixed_member_host_name(1) == "controller-1"


@patch("keywords.cloud_platform.etcd.etcd_fixed_member_keywords.get_logger")
@patch("keywords.base_keyword.get_logger")
@patch("keywords.cloud_platform.etcd.etcd_fixed_member_keywords.EtcdAddressKeywords")
@patch("keywords.cloud_platform.etcd.etcd_fixed_member_keywords.EtcdKeywords")
def test_unknown_fixed_member_is_reported(mock_etcd, mock_address, mock_base_logger, mock_logger):
    """A fixed member that is not in the member list is reported instead of defaulting to a controller."""
    keywords, member_list = build_keywords()
    mock_etcd.return_value.get_member_list.return_value = member_list
    mock_address.return_value.get_cluster_host_addresses.return_value = ADDRESSES

    with pytest.raises(KeywordException):
        keywords.get_fixed_member_host_name(5)


@patch("keywords.cloud_platform.etcd.etcd_fixed_member_keywords.get_logger")
@patch("keywords.base_keyword.get_logger")
@patch("keywords.cloud_platform.etcd.etcd_fixed_member_keywords.LabConnectionKeywords")
@patch("keywords.cloud_platform.etcd.etcd_fixed_member_keywords.EtcdAddressKeywords")
@patch("keywords.cloud_platform.etcd.etcd_fixed_member_keywords.EtcdKeywords")
def test_stop_acts_on_the_service_of_the_hosting_controller(mock_etcd, mock_address, mock_lab, mock_base_logger, mock_logger):
    """The fixed service is stopped on the controller found for the member."""
    keywords, member_list = build_keywords()
    mock_etcd.return_value.get_member_list.return_value = member_list
    mock_address.return_value.get_cluster_host_addresses.return_value = ADDRESSES
    host_ssh = MagicMock()
    mock_lab.return_value.get_ssh_for_hostname.return_value = host_ssh

    with patch.object(EtcdFixedMemberKeywords, "validate_success_return_code"):
        keywords.stop_fixed_member(1)

    mock_lab.return_value.get_ssh_for_hostname.assert_called_with("controller-1")
    assert [call.args[0] for call in host_ssh.send_as_sudo.call_args_list] == ["/usr/local/sbin/pmon-stop etcd-fixed", "systemctl stop etcd-fixed.service"]


@patch("keywords.cloud_platform.etcd.etcd_fixed_member_keywords.get_logger")
@patch("keywords.base_keyword.get_logger")
@patch("keywords.cloud_platform.etcd.etcd_fixed_member_keywords.LabConnectionKeywords")
@patch("keywords.cloud_platform.etcd.etcd_fixed_member_keywords.EtcdAddressKeywords")
@patch("keywords.cloud_platform.etcd.etcd_fixed_member_keywords.EtcdKeywords")
def test_start_asks_pmond_to_start_the_member(mock_etcd, mock_address, mock_lab, mock_base_logger, mock_logger):
    """The member is started through pmond, which also resumes monitoring it, on the controller found for the member."""
    keywords, member_list = build_keywords()
    mock_etcd.return_value.get_member_list.return_value = member_list
    mock_address.return_value.get_cluster_host_addresses.return_value = ADDRESSES
    host_ssh = MagicMock()
    mock_lab.return_value.get_ssh_for_hostname.return_value = host_ssh

    with patch.object(EtcdFixedMemberKeywords, "validate_success_return_code"):
        keywords.start_fixed_member(0)

    mock_lab.return_value.get_ssh_for_hostname.assert_called_with("controller-0")
    host_ssh.send_as_sudo.assert_called_once_with("/usr/local/sbin/pmon-start etcd-fixed")


@patch("keywords.cloud_platform.etcd.etcd_fixed_member_keywords.get_logger")
@patch("keywords.base_keyword.get_logger")
@patch("keywords.cloud_platform.etcd.etcd_fixed_member_keywords.LabConnectionKeywords")
@patch("keywords.cloud_platform.etcd.etcd_fixed_member_keywords.EtcdAddressKeywords")
@patch("keywords.cloud_platform.etcd.etcd_fixed_member_keywords.EtcdKeywords")
def test_stop_and_start_reuse_the_connection_to_the_controller(mock_etcd, mock_address, mock_lab, mock_base_logger, mock_logger):
    """Stopping and then starting a member opens a single ssh connection to the hosting controller."""
    keywords, member_list = build_keywords()
    mock_etcd.return_value.get_member_list.return_value = member_list
    mock_address.return_value.get_cluster_host_addresses.return_value = ADDRESSES
    mock_lab.return_value.get_ssh_for_hostname.return_value = MagicMock()

    with patch.object(EtcdFixedMemberKeywords, "validate_success_return_code"):
        keywords.stop_fixed_member(1)
        keywords.start_fixed_member(1)

    mock_lab.return_value.get_ssh_for_hostname.assert_called_once_with("controller-1")
