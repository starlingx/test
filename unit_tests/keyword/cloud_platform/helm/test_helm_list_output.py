import pytest

from framework.exceptions.keyword_exception import KeywordException
from keywords.cloud_platform.helm.objects.helm_list_output import HelmListOutput

RELEASES_JSON = '[{"name":"machine-operator","namespace":"machine-operator-system","revision":"3","updated":"2026-12-01 16:38:42 +0000 UTC",' '"status":"deployed","chart":"machine-operator-0.1.3","app_version":"0.1.0"},' '{"name":"other","namespace":"machine-operator-system","revision":"1","status":"failed","chart":"other-1.0.0","app_version":"1.0"}]\n'


def test_releases_are_parsed_into_objects_with_getters():
    """Each release in the JSON list becomes an object with getters for its fields."""
    output = HelmListOutput([RELEASES_JSON])
    assert [release.get_name() for release in output.get_releases()] == ["machine-operator", "other"]
    release = output.get_release("machine-operator")
    assert release.get_namespace() == "machine-operator-system"
    assert release.get_chart() == "machine-operator-0.1.3"
    assert release.get_app_version() == "0.1.0"
    assert release.get_revision() == "3"
    assert release.get_status() == "deployed"
    assert "chart machine-operator-0.1.3" in str(release) and "status deployed" in str(release)


def test_lines_other_than_the_json_list_are_skipped():
    """Warnings mixed in from stderr, even ones with brackets, do not break the parsing."""
    output = HelmListOutput(["WARNING: Kubernetes configuration file is group-readable [ignored]\n", RELEASES_JSON])
    assert output.is_release_present("other")


def test_absent_release_and_empty_list():
    """A release that is not listed gives None; an empty list is a valid output with no releases."""
    assert HelmListOutput(RELEASES_JSON).get_release("absent") is None
    empty = HelmListOutput("[]\n")
    assert empty.get_releases() == [] and not empty.is_release_present("machine-operator")


def test_output_without_a_json_list_raises_and_is_never_read_as_absent():
    """Output with no JSON list raises, so a broken read is never mistaken for 'not installed'."""
    with pytest.raises(KeywordException, match="Could not find the JSON release list"):
        HelmListOutput("Error: kubernetes cluster unreachable\n[not json")
