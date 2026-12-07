"""Tests for kubelet configuration under cgroup v2.

Verifies the kubelet cgroupDriver and cgroupRoot expected for cgroup v2 in config.yaml on every host,
in the kubelet-config configmap and in the kubernetes kubelet service parameters, and that the
kubelet service is active.
"""

from pytest import mark

from framework.logging.automation_logger import get_logger
from framework.validation.validation import validate_equals, validate_list_contains, validate_str_contains
from keywords.cloud_platform.cgroup.cgroup_keywords import V2_EXPECTED_VALUES, CgroupKeywords
from keywords.cloud_platform.ssh.lab_connection_keywords import LabConnectionKeywords
from keywords.cloud_platform.system.host.system_host_list_keywords import SystemHostListKeywords
from keywords.cloud_platform.system.service.system_service_parameter_keywords import SystemServiceParameterKeywords
from keywords.files.file_keywords import FileKeywords
from keywords.k8s.configmap.kubectl_get_configmap_keywords import KubectlGetConfigmapKeywords

KUBELET_CONFIGMAP_NAME = "kubelet-config"
KUBELET_CONFIGMAP_NAMESPACE = "kube-system"
KUBELET_CGROUP_SETUP_SCRIPT = "/usr/bin/kubelet-cgroup-setup.sh"


@mark.p2
def test_kubelet_cgroup_v2_config() -> None:
    """Verify kubelet cgroupDriver and cgroupRoot are set for cgroup v2.

    Test Steps:
        - Confirm the system is running cgroup v2
        - Validate kubelet cgroupDriver is systemd and cgroupRoot is /k8sinfra
    """
    ssh = LabConnectionKeywords().get_active_controller_ssh()
    cgroup_kw = CgroupKeywords(ssh)

    get_logger().log_test_case_step("Confirm the system is running cgroup v2")
    cgroup_kw.validate_cgroup_v2()

    get_logger().log_test_case_step("Validate kubelet cgroupDriver and cgroupRoot")
    cgroup_kw.validate_kubelet_config()


@mark.p2
def test_kubelet_service_active() -> None:
    """Verify kubelet service is active.

    Test Steps:
        - Check the kubelet service is active
    """
    ssh = LabConnectionKeywords().get_active_controller_ssh()
    cgroup_kw = CgroupKeywords(ssh)

    get_logger().log_test_case_step("Check kubelet service is active")
    cgroup_kw.validate_kubelet_active()


@mark.p2
def test_kubelet_cgroup_root_configmap() -> None:
    """Verify the kubelet-config configmap has cgroupRoot /k8sinfra.

    Test Steps:
        - Confirm the system is running cgroup v2
        - Read the kubelet-config configmap in kube-system
        - Validate its kubelet configuration has the expected cgroupRoot
    """
    ssh = LabConnectionKeywords().get_active_controller_ssh()

    get_logger().log_test_case_step("Confirm the system is running cgroup v2")
    CgroupKeywords(ssh).validate_cgroup_v2()

    get_logger().log_test_case_step(f"Read the {KUBELET_CONFIGMAP_NAME} configmap")
    configmap = KubectlGetConfigmapKeywords(ssh).get_configmap(KUBELET_CONFIGMAP_NAME, KUBELET_CONFIGMAP_NAMESPACE).get_configmap()

    get_logger().log_test_case_step("Validate cgroupRoot in the configmap")
    kubelet_config = configmap.get_data_value("kubelet") or ""
    validate_str_contains(kubelet_config, f"cgroupRoot: {V2_EXPECTED_VALUES['kubelet_cgroup_root']}", f"{KUBELET_CONFIGMAP_NAME} cgroupRoot")


@mark.p2
def test_kubelet_cgroup_root_service_parameter() -> None:
    """Verify the kubernetes kubelet cgroupRoot service parameter is /k8sinfra.

    Test Steps:
        - Confirm the system is running cgroup v2
        - List the kubernetes kubelet service parameters
        - Validate the cgroupRoot parameter has the expected value
    """
    ssh = LabConnectionKeywords().get_active_controller_ssh()

    get_logger().log_test_case_step("Confirm the system is running cgroup v2")
    CgroupKeywords(ssh).validate_cgroup_v2()

    get_logger().log_test_case_step("List the kubernetes kubelet service parameters")
    parameters = SystemServiceParameterKeywords(ssh).list_service_parameters("kubernetes", "kubelet").get_parameters()

    get_logger().log_test_case_step("Validate the cgroupRoot service parameter")
    cgroup_root_values = [parameter.get_value() for parameter in parameters if parameter.get_name() == "cgroupRoot"]
    validate_list_contains(V2_EXPECTED_VALUES["kubelet_cgroup_root"], cgroup_root_values, "kubelet cgroupRoot service parameter")


@mark.p2
def test_kubelet_cgroup_root_on_all_hosts() -> None:
    """Verify the kubelet cgroupRoot and the cgroup setup script use the new name on every host.

    Test Steps:
        - Confirm the system is running cgroup v2
        - List the controller and compute hosts
        - On each host, validate the kubelet config.yaml cgroup settings
        - On each host, validate the kubelet cgroup setup script uses the k8sinfra name
    """
    lab_connection_keywords = LabConnectionKeywords()
    ssh = lab_connection_keywords.get_active_controller_ssh()

    get_logger().log_test_case_step("Confirm the system is running cgroup v2")
    CgroupKeywords(ssh).validate_cgroup_v2()

    get_logger().log_test_case_step("List the controller and compute hosts")
    host_names = [host.get_host_name() for host in SystemHostListKeywords(ssh).get_system_host_list().get_controllers_and_computes()]
    get_logger().log_info(f"Hosts: {host_names}")

    for host_name in host_names:
        host_ssh = lab_connection_keywords.get_ssh_for_hostname(host_name)

        get_logger().log_test_case_step(f"[{host_name}] Validate the kubelet config.yaml cgroup settings")
        host_cgroup_keywords = CgroupKeywords(host_ssh)
        host_cgroup_keywords.validate_kubelet_config()

        get_logger().log_test_case_step(f"[{host_name}] Validate {KUBELET_CGROUP_SETUP_SCRIPT} uses the k8sinfra name")
        setup_script_matches = FileKeywords(host_ssh).get_file_matches(KUBELET_CGROUP_SETUP_SCRIPT, "k8sinfra")
        validate_equals(setup_script_matches.has_matches(), True, f"{host_name} {KUBELET_CGROUP_SETUP_SCRIPT} uses k8sinfra")
