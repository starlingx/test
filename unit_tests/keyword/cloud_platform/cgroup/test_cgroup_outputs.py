"""Unit tests for the cgroup Output classes."""

from keywords.cloud_platform.cgroup.object.cgroup_directory_listing_output import CgroupDirectoryListingOutput
from keywords.cloud_platform.cgroup.object.cgroup_lines_output import CgroupLinesOutput
from keywords.cloud_platform.cgroup.object.cgroup_subtree_control_output import CgroupSubtreeControlOutput

PROMPT = "sysadmin@controller-0:~$"


def test_lines_output_accepts_string_and_list_and_drops_prompt_and_blanks() -> None:
    """A string and a list parse to the same lines, without blank lines or the prompt."""
    assert CgroupLinesOutput(f"a\n\n b \n{PROMPT}").get_lines() == ["a", "b"]
    assert CgroupLinesOutput(["a", "", " b ", PROMPT]).get_lines() == ["a", "b"]


def test_lines_output_handles_empty_output() -> None:
    """Empty string and empty list give no lines."""
    assert CgroupLinesOutput("").get_lines() == []
    assert CgroupLinesOutput([]).get_lines() == []


def test_subtree_control_matches_whole_controller_names() -> None:
    """cpu is not enabled just because cpuset is."""
    output = CgroupSubtreeControlOutput(["cpuset io memory", PROMPT])
    assert output.get_controllers() == ["cpuset", "io", "memory"]
    assert "cpuset" in output.get_controllers()
    assert "cpu" not in output.get_controllers()


def test_subtree_control_empty_file_enables_nothing() -> None:
    """An empty cgroup.subtree_control has no controllers."""
    output = CgroupSubtreeControlOutput([PROMPT])
    assert output.get_controllers() == []
    assert "cpu" not in output.get_controllers()


def test_directory_listing_separates_pod_and_qos_slices() -> None:
    """Pod slices and QoS slices are told apart, and other files are ignored."""
    output = CgroupDirectoryListingOutput(
        [
            "cgroup.procs\tk8sinfra_stx-kubepods-burstable.slice",
            "k8sinfra_stx-kubepods-pod1_a2.slice k8sinfra_stx-kubepods-besteffort.slice",
            "k8sinfra_stx-kubepods-burstable-pod3_b4.slice",
            PROMPT,
        ]
    )
    assert output.get_pod_slice_names() == ["k8sinfra_stx-kubepods-pod1_a2.slice", "k8sinfra_stx-kubepods-burstable-pod3_b4.slice"]
    assert output.get_qos_slice_names() == ["k8sinfra_stx-kubepods-burstable.slice", "k8sinfra_stx-kubepods-besteffort.slice"]


def test_directory_listing_without_pods() -> None:
    """A listing with only QoS slices has no pod slices."""
    output = CgroupDirectoryListingOutput(["k8sinfra-kubepods-burstable.slice", "k8sinfra-kubepods-besteffort.slice", PROMPT])
    assert output.get_pod_slice_names() == []
