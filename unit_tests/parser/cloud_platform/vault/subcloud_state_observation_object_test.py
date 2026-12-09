"""Unit tests for SubcloudStateObservationObject."""

from keywords.cloud_platform.system.vault.objects.subcloud_state_observation_object import SubcloudStateObservationObject


def test_a_subcloud_that_stays_healthy_has_no_unhealthy_state():
    """Every observation of a managed, online, complete and in-sync subcloud is healthy."""
    observations = SubcloudStateObservationObject()
    observations.add("managed", "online", "complete", "in-sync")
    observations.add("managed", "online", "complete", "in-sync")
    assert observations.get_count() == 2
    assert observations.get_unhealthy_states() == []


def test_each_distinct_unhealthy_state_is_reported_once():
    """Offline and out-of-sync observations are reported, sorted and without repeats."""
    observations = SubcloudStateObservationObject()
    observations.add("managed", "online", "complete", "in-sync")
    observations.add("managed", "offline", "complete", "in-sync")
    observations.add("managed", "online", "complete", "out-of-sync")
    observations.add("managed", "offline", "complete", "in-sync")
    assert observations.get_unhealthy_states() == ["managed/offline/complete/in-sync", "managed/online/complete/out-of-sync"]


def test_no_observation_has_no_unhealthy_state_and_zero_count():
    """Nothing observed gives a count of zero, which the test checks separately."""
    observations = SubcloudStateObservationObject()
    assert observations.get_count() == 0
    assert observations.get_unhealthy_states() == []
