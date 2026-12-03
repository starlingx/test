"""Tests for k8sinfra systemd slice and cgroup directory structure.

Verifies the k8sinfra.slice (cgroup v2) is active with the correct controllers delegated,
and that the cgroup hierarchy uses the k8sinfra, k8sinfra_stx and k8splatform slices
with the old k8s-infra name gone.
"""

from pytest import mark

from framework.logging.automation_logger import get_logger
from framework.validation.validation import validate_equals, validate_greater_than, validate_list_contains
from keywords.cloud_platform.cgroup.cgroup_keywords import CgroupKeywords
from keywords.cloud_platform.ssh.lab_connection_keywords import LabConnectionKeywords
from keywords.files.file_keywords import FileKeywords
from keywords.linux.systemctl.systemctl_is_active_keywords import SystemCTLIsActiveKeywords

CGROUP_ROOT_PATH = "/sys/fs/cgroup"
K8SINFRA_SLICE_PATH = f"{CGROUP_ROOT_PATH}/k8sinfra.slice"
KUBEPODS_SLICE_PATH = f"{K8SINFRA_SLICE_PATH}/k8sinfra-kubepods.slice"
OLD_SLICE_PATH = f"{CGROUP_ROOT_PATH}/k8s-infra.slice"
KUBELET_CONFIG_PATH = "/var/lib/kubelet/config.yaml"
STX_SLICE_PATH = f"{CGROUP_ROOT_PATH}/k8sinfra_stx.slice"
STX_KUBEPODS_SLICE_PATH = f"{STX_SLICE_PATH}/k8sinfra_stx-kubepods.slice"
# k8sinfra.slice does not delegate cpuset to its children: pods run under k8sinfra_stx.slice, which does.
K8SINFRA_SUBTREE_CONTROLLERS = ["cpu", "memory", "io"]
STX_SUBTREE_CONTROLLERS = ["cpuset", "cpu", "memory", "io"]


@mark.p2
def test_k8sinfra_slice_active() -> None:
    """Verify k8sinfra.slice is active with delegated controllers.

    Test Steps:
        - Check systemctl status of k8sinfra.slice
        - Validate slice is active
        - Read cgroup.controllers for the slice
        - Validate cpuset, cpu, io, memory, pids controllers are delegated
    """
    ssh = LabConnectionKeywords().get_active_controller_ssh()

    get_logger().log_test_case_step("Check k8sinfra.slice is active")
    is_active_keywords = SystemCTLIsActiveKeywords(ssh)
    status = is_active_keywords.is_active("k8sinfra.slice")
    validate_equals(status, "active", "k8sinfra.slice is active")

    get_logger().log_test_case_step("Validate delegated controllers")
    file_keywords = FileKeywords(ssh)
    output = file_keywords.read_file_with_sudo("/sys/fs/cgroup/k8sinfra.slice/cgroup.controllers")
    controllers = output[0].strip() if output else ""
    get_logger().log_info(f"Delegated controllers: {controllers}")

    # Match whole controller names: "cpu" is a substring of "cpuset", so a substring check
    # would pass even if only cpuset were delegated.
    delegated_controllers = controllers.split()
    for ctrl in ["cpuset", "cpu", "io", "memory", "pids"]:
        validate_list_contains(ctrl, delegated_controllers, f"k8sinfra.slice has '{ctrl}' controller")


@mark.p2
def test_k8sinfra_slice_hierarchy() -> None:
    """Verify the cgroup hierarchy uses the k8sinfra slice structure and not the old k8s-infra name.

    Test Steps:
        - Confirm the system is running cgroup v2
        - Validate k8sinfra.slice, k8sinfra_stx.slice and k8splatform.slice exist at the cgroup root
        - Validate the kubepods slice exists under k8sinfra.slice
        - Validate the burstable and besteffort slices exist under the kubepods slice
        - Validate cpu, memory and io are enabled in cgroup.subtree_control at the k8sinfra.slice and kubepods levels
        - Validate cpuset, cpu, memory and io are enabled in cgroup.subtree_control at the k8sinfra_stx.slice and kubepods levels
        - Validate pod slice directories exist under the k8sinfra_stx kubepods slice
        - Validate the old k8s-infra.slice does not exist and the kubelet config does not reference k8s-infra
    """
    ssh = LabConnectionKeywords().get_active_controller_ssh()
    file_keywords = FileKeywords(ssh)
    cgroup_keywords = CgroupKeywords(ssh)

    get_logger().log_test_case_step("Confirm the system is running cgroup v2")
    cgroup_keywords.validate_cgroup_v2()

    get_logger().log_test_case_step("Validate the k8sinfra, k8sinfra_stx and k8splatform slices exist")
    for slice_name in ["k8sinfra.slice", "k8sinfra_stx.slice", "k8splatform.slice"]:
        slice_path = f"{CGROUP_ROOT_PATH}/{slice_name}"
        validate_equals(file_keywords.file_exists(slice_path), True, f"{slice_path} exists")

    get_logger().log_test_case_step("Validate the kubepods slice exists under k8sinfra.slice")
    validate_equals(file_keywords.file_exists(KUBEPODS_SLICE_PATH), True, f"{KUBEPODS_SLICE_PATH} exists")

    get_logger().log_test_case_step("Validate the burstable and besteffort slices exist under the kubepods slice")
    for qos_slice in ["k8sinfra-kubepods-burstable.slice", "k8sinfra-kubepods-besteffort.slice"]:
        qos_path = f"{KUBEPODS_SLICE_PATH}/{qos_slice}"
        validate_equals(file_keywords.file_exists(qos_path), True, f"{qos_path} exists")

    get_logger().log_test_case_step("Validate the controllers enabled in cgroup.subtree_control at the k8sinfra.slice levels")
    cgroup_keywords.validate_subtree_controllers([K8SINFRA_SLICE_PATH, KUBEPODS_SLICE_PATH], K8SINFRA_SUBTREE_CONTROLLERS)

    get_logger().log_test_case_step("Validate the controllers enabled in cgroup.subtree_control at the k8sinfra_stx.slice levels")
    cgroup_keywords.validate_subtree_controllers([STX_SLICE_PATH, STX_KUBEPODS_SLICE_PATH], STX_SUBTREE_CONTROLLERS)

    get_logger().log_test_case_step("Validate pod slice directories exist under the k8sinfra_stx kubepods slice")
    pod_slices = cgroup_keywords.get_pod_slices(STX_KUBEPODS_SLICE_PATH).get_pod_slice_names()
    get_logger().log_info(f"Pod slices under the k8sinfra_stx kubepods slice: {pod_slices[:5]}")
    validate_greater_than(len(pod_slices), 0, f"pod slice directories found under {STX_KUBEPODS_SLICE_PATH}")

    get_logger().log_test_case_step("Validate the old k8s-infra name is gone")
    validate_equals(file_keywords.file_exists(OLD_SLICE_PATH), False, f"{OLD_SLICE_PATH} does not exist")
    old_name_lines = file_keywords.get_file_matches(KUBELET_CONFIG_PATH, "k8s-infra").get_matching_lines()
    validate_equals(old_name_lines, [], "the kubelet config.yaml does not reference k8s-infra")


@mark.p2
def test_cpuset_controller_enabled_in_hierarchy() -> None:
    """Verify the cpuset controller is enabled at each level of the cgroup v2 hierarchy that pods run in.

    cpuset is enabled at the cgroup root and at the k8sinfra_stx.slice and its kubepods slice, which is
    where pods are placed. k8sinfra.slice itself does not delegate cpuset to its children.

    Test Steps:
        - Confirm the system is running cgroup v2
        - Validate cpuset is enabled in cgroup.subtree_control at the cgroup root
        - Validate cpuset is enabled in cgroup.subtree_control at the k8sinfra_stx.slice and its kubepods slice
    """
    ssh = LabConnectionKeywords().get_active_controller_ssh()
    cgroup_keywords = CgroupKeywords(ssh)

    get_logger().log_test_case_step("Confirm the system is running cgroup v2")
    cgroup_keywords.validate_cgroup_v2()

    get_logger().log_test_case_step("Validate cpuset is enabled at the cgroup root")
    cgroup_keywords.validate_subtree_controllers([CGROUP_ROOT_PATH], ["cpuset"])

    get_logger().log_test_case_step("Validate cpuset is enabled at the k8sinfra_stx.slice and its kubepods slice")
    cgroup_keywords.validate_subtree_controllers([STX_SLICE_PATH, STX_KUBEPODS_SLICE_PATH], ["cpuset"])
