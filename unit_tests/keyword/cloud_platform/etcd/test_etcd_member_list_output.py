"""Unit tests for EtcdMemberListOutput, the parser of 'etcdctl member list -w json'."""

import pytest

from framework.exceptions.keyword_exception import KeywordException
from keywords.cloud_platform.etcd.objects.etcd_member_list_output import EtcdMemberListOutput

MEMBER_LIST_JSON = '{"header":{"cluster_id":1,"member_id":2,"raft_term":3},"members":[' '{"ID":10,"name":"controller","peerURLs":["https://192.168.206.1:2380"],"clientURLs":["https://192.168.206.1:2379"]},' '{"ID":11,"name":"fixed-0","peerURLs":["https://192.168.206.2:2380"],"clientURLs":["https://192.168.206.2:2379"]},' '{"ID":12,"name":"","peerURLs":["https://192.168.206.3:2380"]},' '{"ID":13,"name":"learner","peerURLs":["https://192.168.206.4:2380"],"clientURLs":["https://192.168.206.4:2379"],"isLearner":true}' "]}"


def test_parses_every_member_with_its_hex_id():
    """Every member is parsed and its numeric ID is rendered in hex like etcdctl prints it."""
    output = EtcdMemberListOutput(MEMBER_LIST_JSON)
    assert [member.get_member_id() for member in output.get_members()] == ["a", "b", "c", "d"]
    assert output.get_member_names() == ["controller", "fixed-0", "", "learner"]


def test_started_members_exclude_members_without_name_or_client_urls():
    """A member that was added but never started has no name and no client urls, so it is not started."""
    output = EtcdMemberListOutput(MEMBER_LIST_JSON)
    assert [member.get_name() for member in output.get_started_members()] == ["controller", "fixed-0", "learner"]


def test_learners_do_not_count_as_voting_members():
    """Learners do not vote, so they are left out of the voting member count."""
    output = EtcdMemberListOutput(MEMBER_LIST_JSON)
    assert output.get_voting_member_count() == 3


def test_json_is_found_after_warnings_and_before_the_shell_prompt():
    """Client warnings before the document and the shell prompt after it are ignored."""
    noisy_output = ["WARNING: package etcd is deprecated\n", MEMBER_LIST_JSON, "\nsysadmin@controller-0:~$ "]
    output = EtcdMemberListOutput(noisy_output)
    assert len(output.get_members()) == 4


def test_get_member_returns_the_named_member():
    """get_member returns the member with the given name."""
    output = EtcdMemberListOutput(MEMBER_LIST_JSON)
    assert output.get_member("fixed-0").get_client_urls() == ["https://192.168.206.2:2379"]


def test_get_member_raises_for_an_unknown_name():
    """get_member raises when no member has the given name."""
    output = EtcdMemberListOutput(MEMBER_LIST_JSON)
    with pytest.raises(KeywordException, match="No etcd member named fixed-9"):
        output.get_member("fixed-9")


def test_output_without_a_member_list_raises():
    """An output that holds no member list document is reported as an error."""
    with pytest.raises(KeywordException, match="Could not find the member list json document"):
        EtcdMemberListOutput("Error: context deadline exceeded")
