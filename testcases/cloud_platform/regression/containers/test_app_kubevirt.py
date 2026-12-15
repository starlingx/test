from typing import Optional

from pytest import FixtureRequest, mark

from config.configuration_manager import ConfigurationManager
from framework.logging.automation_logger import get_logger
from framework.resources.resource_finder import get_stx_resource_path
from framework.ssh.ssh_connection import SSHConnection
from framework.validation.validation import validate_equals, validate_equals_with_retry, validate_list_contains, validate_none
from keywords.cloud_platform.ssh.lab_connection_keywords import LabConnectionKeywords
from keywords.cloud_platform.system.application.system_application_apply_keywords import SystemApplicationApplyKeywords
from keywords.cloud_platform.system.application.system_application_list_keywords import SystemApplicationListKeywords
from keywords.cloud_platform.system.application.system_application_remove_keywords import SystemApplicationRemoveKeywords
from keywords.cloud_platform.system.application.system_application_upload_keywords import SystemApplicationUploadKeywords
from keywords.cloud_platform.system.helm.system_helm_override_keywords import SystemHelmOverrideKeywords
from keywords.cloud_platform.system.host.system_host_label_keywords import SystemHostLabelKeywords
from keywords.cloud_platform.system.host.system_host_list_keywords import SystemHostListKeywords
from keywords.cloud_platform.system.host.system_host_lock_keywords import SystemHostLockKeywords
from keywords.cloud_platform.system.host.system_host_reboot_keywords import SystemHostRebootKeywords
from keywords.cloud_platform.system.host.system_host_swact_keywords import SystemHostSwactKeywords
from keywords.cloud_platform.virtctl.virtctl_keywords import VirtctlKeywords
from keywords.files.file_keywords import FileKeywords
from keywords.files.yaml_keywords import YamlKeywords
from keywords.k8s.cat.cat_cpu_manager_state_keywords import CatCpuManagerStateKeywords
from keywords.k8s.clusterrolebinding.kubectl_create_clusterrolebinding_keywords import KubectlCreateClusterRoleBindingKeywords
from keywords.k8s.crd.kubectl_wait_crd_keywords import KubectlWaitCrdKeywords
from keywords.k8s.files.kubectl_file_apply_keywords import KubectlFileApplyKeywords
from keywords.k8s.files.kubectl_file_delete_keywords import KubectlFileDeleteKeywords
from keywords.k8s.helm.kubectl_get_helm_keywords import KubectlGetHelmKeywords
from keywords.k8s.node.kubectl_label_node_keywords import KubectlLabelNodeKeywords
from keywords.k8s.node.kubectl_node_taint_keywords import KubectlNodeTaintKeywords
from keywords.k8s.node.kubectl_nodes_keywords import KubectlNodesKeywords
from keywords.k8s.patch.kubectl_apply_patch_keywords import KubectlApplyPatchKeywords
from keywords.k8s.pods.kubectl_get_pods_keywords import KubectlGetPodsKeywords
from keywords.k8s.pods.kubectl_wait_pod_keywords import KubectlWaitPodKeywords
from keywords.k8s.rollout.kubectl_rollout_restart_keywords import KubectlRolloutRestartKeywords
from keywords.k8s.rollout.kubectl_rollout_status_keywords import KubectlRolloutStatusKeywords
from keywords.k8s.secret.kubectl_create_secret_keywords import KubectlCreateSecretsKeywords
from keywords.k8s.secret.kubectl_delete_secret_keywords import KubectlDeleteSecretsKeywords
from keywords.k8s.secret.kubectl_get_secret_keywords import KubectlGetSecretsKeywords
from keywords.k8s.service.kubectl_delete_service_keywords import KubectlDeleteServiceKeywords
from keywords.k8s.service.kubectl_get_service_keywords import KubectlGetServiceKeywords
from keywords.k8s.vm.kubectl_datavolume_keywords import KubectlDatavolumeKeywords
from keywords.k8s.vm.kubectl_delete_vm_keywords import KubectlDeleteVmKeywords
from keywords.k8s.vm.kubectl_get_vm_keywords import KubectlGetVmKeywords
from keywords.k8s.vm.kubectl_get_vmi_keywords import KubectlGetVmiKeywords
from keywords.linux.ln.ln_keywords import LnKeywords
from keywords.linux.ls.ls_keywords import LsKeywords
from keywords.linux.wget.wget_manifest_keywords import ImageManifestKeywords
from keywords.linux.which.which_keywords import WhichKeywords

APP_NAME = "kubevirt-app"
KUBEVIRT_VM_DIR = "/home/sysadmin/kubevirt"
KUBEVIRT_REGISTRY_SECRET = "default-registry-key"
KUBEVIRT_NAMESPACE = "kubevirt"
CDI_NAMESPACE = "cdi"
CHART_PATH = "/usr/local/share/applications/helm/kubevirt-app-[0-9]*"
CHART_NAME = "kube-system-kubevirt-app"
KUBE_SYSTEM_NAMESPACE = "kube-system"

# Helm user override target for the kubevirt chart (see 'system helm-override-list kubevirt-app')
KUBEVIRT_HELM_CHART = "kubevirt-app"
# Feature gates needed by VMs with dedicatedCpuPlacement. Snapshot is the application default and
# must stay in the list because the override replaces the whole featureGates list.
CPU_MANAGER_FEATURE_GATES = ["Snapshot", "CPUManager"]

# Expected pod name patterns
KUBEVIRT_EXPECTED_PODS = ["virt-api", "virt-operator", "kubevirt-daemonset"]
CDI_EXPECTED_PODS = ["cdi-apiserver", "cdi-deployment", "cdi-operator", "cdi-uploadproxy"]
# Seconds to wait for the CDI and KubeVirt pods and the kv CR to become ready. Observed
# startup across lab runs: pods Running within 44 s, kv CR Available within 66 s.
KUBEVIRT_READY_TIMEOUT = 120
# Wait for the kubevirt and CDI pods to be Running right after the apply.
KUBEVIRT_PODS_RUNNING_TIMEOUT = 180

# Windows Server VM; these must match resources/cloud_platform/containers/kubevirt/winserv2019.yaml.
WINDOWS_VM_NAME = "winserv2019"
WINDOWS_VM_DISK_NAME = "winserv2019-disk"
WINDOWS_VM_MANIFEST = "winserv2019.yaml"

# For virtctl setup
PATH_VARIABLE = "/home/sysadmin/bin"
VIRTCTL_PATH = "/home/sysadmin/bin/virtctl"
# On current builds the kubevirt-app installs the virtctl binary here rather than
# directly in /home/sysadmin/bin; setup_virtctl_on_controller symlinks it.
VIRTCTL_INSTALL_PATH = "/var/opt/kubevirt/virtctl"


def setup_virtctl_on_controller(ssh_connection: SSHConnection) -> None:
    """
    Setup virtctl on a single controller.

    The kubevirt-app installs the virtctl binary at /var/opt/kubevirt/virtctl.
    This function ensures a usable virtctl at /home/sysadmin/bin/virtctl: if it is
    already present there it is used as-is; otherwise a symlink is created from the
    install location. Some older builds install directly to /home/sysadmin/bin.
    Each failure is validated where it happens, so the error names the cause.

    Args:
        ssh_connection (SSHConnection): SSH connection to controller.
    """
    file_keywords = FileKeywords(ssh_connection)
    file_keywords.create_directory(PATH_VARIABLE)

    if file_keywords.file_exists(VIRTCTL_PATH):
        get_logger().log_info(f"virtctl already present at {VIRTCTL_PATH}")
    else:
        get_logger().log_info(f"virtctl not at {VIRTCTL_PATH}; checking install location {VIRTCTL_INSTALL_PATH}")
        validate_equals(file_keywords.file_exists(VIRTCTL_INSTALL_PATH), True, f"virtctl should be installed at {VIRTCTL_INSTALL_PATH} (it is not at {VIRTCTL_PATH} either)")
        get_logger().log_info(f"Symlinking {VIRTCTL_INSTALL_PATH} -> {VIRTCTL_PATH}")
        LnKeywords(ssh_connection).create_symbolic_link_to_a_file(VIRTCTL_INSTALL_PATH, VIRTCTL_PATH, sudo=True)
        validate_equals(file_keywords.file_exists(VIRTCTL_PATH), True, f"virtctl symlink {VIRTCTL_PATH} -> {VIRTCTL_INSTALL_PATH} should exist after creating it")

    ssh_connection.close()


def setup_virtctl(ssh_connection: SSHConnection) -> None:
    """
    Setup virtctl client executable to be accessible from sysadmin's PATH.

    Args:
        ssh_connection (SSHConnection): SSH connection to active controller.
    """
    system_host_list = SystemHostListKeywords(ssh_connection)
    controllers = system_host_list.get_controllers()

    # Create symbolic link to virtctl on all controllers
    for controller in controllers:
        controller_name = controller.get_host_name()
        get_logger().log_info(f"Setting up virtctl on {controller_name}")
        controller_ssh = LabConnectionKeywords().get_ssh_for_hostname(controller_name)
        setup_virtctl_on_controller(controller_ssh)
        ssh_connection.close()

    get_logger().log_info("Validating virtctl is set up properly")
    which_keywords = WhichKeywords(ssh_connection)
    which_keywords.which_process("virtctl")


def remove_virtctl(ssh_connection: SSHConnection) -> None:
    """
    Remove virtctl client executable from sysadmin's PATH.

    Args:
        ssh_connection (SSHConnection): SSH connection to active controller.
    """
    get_logger().log_info("Removing virtctl from all controllers")
    system_host_list = SystemHostListKeywords(ssh_connection)
    controllers = system_host_list.get_controllers()

    for controller in controllers:
        controller_name = controller.get_host_name()
        get_logger().log_info(f"Removing virtctl from {controller_name}")
        controller_ssh = LabConnectionKeywords().get_ssh_for_hostname(controller_name)
        file_keywords = FileKeywords(controller_ssh)
        file_keywords.delete_file(VIRTCTL_PATH)
        file_keywords.delete_directory(PATH_VARIABLE)


def setup_kubevirt_environment(ssh_connection: SSHConnection, feature_gates: list[str] = None) -> None:
    """
    Setup kubevirt application.

    Args:
        ssh_connection (SSHConnection): SSH connection to active controller.
        feature_gates (list[str]): KubeVirt feature gates to enable through a helm user override
            before the apply. The list replaces the default one, so it must also keep the default
            gates (e.g. Snapshot). None keeps the application defaults.
    """
    get_logger().log_info(f"Uploading {APP_NAME} application")
    apply_keywords = SystemApplicationApplyKeywords(ssh_connection)
    actual_chart = LsKeywords(ssh_connection).get_first_matching_file(CHART_PATH)
    SystemApplicationUploadKeywords(ssh_connection).upload_app_if_needed(APP_NAME, actual_chart)

    if feature_gates:
        enable_kubevirt_feature_gates(ssh_connection, feature_gates)

    get_logger().log_info(f"Applying {APP_NAME} application")
    if apply_keywords.is_already_applied(APP_NAME):
        get_logger().log_info(f"{APP_NAME} already applied; skipping apply")
    else:
        # The first apply pulls the images into registry.local and can take longer than
        # the default 300 seconds.
        apply_keywords.system_application_apply(APP_NAME, timeout=1800)

    # Verify all kubevirt and cdi pods are running
    get_logger().log_info("Verifying kubevirt pods are running")
    kubectl_pods = KubectlGetPodsKeywords(ssh_connection)
    # virt-operator creates virt-api only after its install strategy job completes, about a
    # minute after the app reports applied, so the wait must cover that delay.
    kubectl_pods.wait_for_pods_to_reach_status(expected_status="Running", pod_names=CDI_EXPECTED_PODS, namespace=CDI_NAMESPACE, timeout=KUBEVIRT_PODS_RUNNING_TIMEOUT)
    kubectl_pods.wait_for_pods_to_reach_status(expected_status="Running", pod_names=KUBEVIRT_EXPECTED_PODS, namespace=KUBEVIRT_NAMESPACE, timeout=KUBEVIRT_PODS_RUNNING_TIMEOUT)

    # Wait for kubevirt to be fully ready (virt-api pods ready + KubeVirt CR available)
    get_logger().log_info("Waiting for kubevirt to be fully ready")
    kubectl_wait = KubectlWaitPodKeywords(ssh_connection)
    kubectl_wait.wait_for_pods_ready(label="kubevirt.io=virt-api", namespace=KUBEVIRT_NAMESPACE, timeout=KUBEVIRT_READY_TIMEOUT)
    KubectlWaitCrdKeywords(ssh_connection).wait_for_condition(resource="kv", resource_name="kubevirt", condition="Available", namespace=KUBEVIRT_NAMESPACE, timeout=KUBEVIRT_READY_TIMEOUT)

    # The CDI operator can replace its deployments a second time right after the
    # apply, so a Running pod may still be an old replica being terminated. Wait for
    # each rollout to finish before a test uses CDI (DataVolume upload).
    get_logger().log_info("Waiting for the CDI deployments rollout to complete")
    kubectl_rollout = KubectlRolloutStatusKeywords(ssh_connection)
    for deployment in CDI_EXPECTED_PODS:
        kubectl_rollout.wait_for_deployment_rollout(namespace=CDI_NAMESPACE, deployment=deployment, timeout=300)

    # setting up virtctl
    get_logger().log_info("Setting up virtctl on all controllers")
    setup_virtctl(ssh_connection)


def verify_kubevirt_helmchart_removed(ssh_connection: SSHConnection) -> None:
    """Verify that kubevirt entry is removed from HelmChart list.

    Args:
        ssh_connection (SSHConnection): SSH connection to active controller.
    """
    get_logger().log_info("Verifying kubevirt HelmChart is removed")
    kubectl_helmchart = KubectlGetHelmKeywords(ssh_connection)
    chart = kubectl_helmchart.get_helmchart_by_name(CHART_NAME, KUBE_SYSTEM_NAMESPACE)
    validate_none(chart, "kubevirt HelmChart should be removed")


def cleanup_kubevirt_environment(ssh_connection: SSHConnection) -> None:
    """
    Clean up kubevirt test resources.

    Deletes leftover VMs first so their memory is reclaimed (leftover VMs/virt-launcher
    pods otherwise accumulate across runs and have been observed to trip the 100.103
    platform-memory alarm), then force-removes kubevirt-app (so a stalled 'removing' or
    'remove-failed' state is cleared instead of timing out), then removes virtctl.

    Order:
        1. Delete every kubevirt VM/VMI across all namespaces (--ignore-not-found makes
           a 'no resources' case a no-op; --wait=false skips blocking on finalizers).
        2. Remove+delete kubevirt-app with force so a wedged removal is cleared.
        3. Delete the registry pull-secret from the namespaces the VM-launch helpers use.
        4. Remove the virtctl client binary.

    Args:
        ssh_connection (SSHConnection): SSH connection to active controller.
    """
    get_logger().log_info("Cleaning up kubevirt test resources")

    # 1. Delete all kubevirt VMs/VMIs across namespaces first so their memory is reclaimed
    #    before the app removal. --ignore-not-found makes a 'no resources' case a no-op,
    #    and --wait=false returns without blocking on finalizers.
    delete_vms = KubectlDeleteVmKeywords(ssh_connection)
    delete_vms.cleanup_all_vms(all_namespaces=True, wait=False)
    delete_vms.cleanup_all_vmis(all_namespaces=True, wait=False)

    # 2. Remove+delete kubevirt-app. Force the removal so a wedged 'removing' or
    #    'remove-failed' state is cleared instead of timing out.
    system_app_remove = SystemApplicationRemoveKeywords(ssh_connection)
    system_app_remove.cleanup_app_if_present(app_name=APP_NAME, force_removal=True, force_deletion=True, timeout_in_seconds=300)

    # 3. Remove the registry pull-secret created by setup_registry_secret from the
    #    namespaces the VM-launch helpers use (idempotent; a missing secret is a no-op).
    delete_secrets = KubectlDeleteSecretsKeywords(ssh_connection)
    for secret_namespace in ("default", CDI_NAMESPACE):
        delete_secrets.cleanup_secret(KUBEVIRT_REGISTRY_SECRET, secret_namespace)

    # 4. Remove virtctl client.
    remove_virtctl(ssh_connection)


def setup_registry_secret(ssh_connection: SSHConnection, request: Optional[FixtureRequest] = None, namespace: str = "default") -> None:
    """Create a docker-registry secret and patch the default service account for image pulls.

    Reads the local registry credentials from the docker configuration and creates
    a Kubernetes secret in the given namespace. Then patches the default service account
    to use that secret for image pulls. When request is given, registers a finalizer
    to clean up the secret on teardown.

    Args:
        ssh_connection (SSHConnection): SSH connection to active controller.
        request (Optional[FixtureRequest]): Pytest request object for registering the
            secret-cleanup finalizer. None skips the finalizer; the secret is then
            removed by cleanup_kubevirt_environment.
        namespace (str): Namespace to create the secret in. Defaults to 'default'.
    """
    local_registry = ConfigurationManager.get_docker_config().get_local_registry()
    secret_names = KubectlGetSecretsKeywords(ssh_connection).get_secret_names(namespace=namespace)

    if KUBEVIRT_REGISTRY_SECRET not in secret_names:
        get_logger().log_info(f"Creating registry secret {KUBEVIRT_REGISTRY_SECRET} in namespace {namespace}")
        KubectlCreateSecretsKeywords(ssh_connection).create_secret_for_registry(
            registry=local_registry,
            secret_name=KUBEVIRT_REGISTRY_SECRET,
            namespace=namespace,
        )

        if request is not None:

            def teardown_secret():
                get_logger().log_teardown_step(f"Deleting registry secret {KUBEVIRT_REGISTRY_SECRET}")
                KubectlDeleteSecretsKeywords(ssh_connection).cleanup_secret(KUBEVIRT_REGISTRY_SECRET, namespace)

            request.addfinalizer(teardown_secret)
    else:
        get_logger().log_info(f"Registry secret {KUBEVIRT_REGISTRY_SECRET} already exists in namespace {namespace}")

    get_logger().log_info(f"Patching default service account with imagePullSecrets in {namespace}")
    args_sa = '{"imagePullSecrets":[{"name":"' + KUBEVIRT_REGISTRY_SECRET + '"}]}'
    KubectlApplyPatchKeywords(ssh_connection).apply_patch_saccount(
        "default",
        namespace,
        args_sa,
    )


def setup_platform_registry_secret(ssh_connection: SSHConnection, request: FixtureRequest, namespace: str = "default") -> None:
    """Copy the platform registry pull secret into the namespace that pulls from registry.local.

    CDI starts its upload pod in the DataVolume namespace and pulls cdi-uploadserver from
    registry.local with the default-registry-key secret. The secret created by
    setup_registry_secret uses the framework docker credentials, which registry.local
    does not accept on every lab, so the pull fails with 'insufficient_scope'. The
    platform's own kube-system/default-registry-key holds a credential that
    registry.local accepts. Registers a finalizer to delete the copy on teardown.

    Args:
        ssh_connection (SSHConnection): SSH connection to active controller.
        request (FixtureRequest): Pytest request object for registering teardown.
        namespace (str): Namespace to copy the secret into. Defaults to 'default'.
    """
    secret_names = KubectlGetSecretsKeywords(ssh_connection).get_secret_names(namespace=namespace)
    if KUBEVIRT_REGISTRY_SECRET in secret_names:
        get_logger().log_info(f"Registry secret {KUBEVIRT_REGISTRY_SECRET} already exists in namespace {namespace}")
        return

    get_logger().log_info(f"Copying registry secret {KUBEVIRT_REGISTRY_SECRET} from {KUBE_SYSTEM_NAMESPACE} to {namespace}")
    KubectlCreateSecretsKeywords(ssh_connection).copy_secret_between_namespaces(KUBEVIRT_REGISTRY_SECRET, KUBE_SYSTEM_NAMESPACE, namespace)

    def teardown_secret():
        get_logger().log_teardown_step(f"Deleting registry secret {KUBEVIRT_REGISTRY_SECRET}")
        KubectlDeleteSecretsKeywords(ssh_connection).cleanup_secret(KUBEVIRT_REGISTRY_SECRET, namespace)

    request.addfinalizer(teardown_secret)


def enable_kubevirt_feature_gates(ssh_connection: SSHConnection, feature_gates: list[str]) -> None:
    """Enable KubeVirt feature gates through a helm user override on the kubevirt chart.

    The KubeVirt CR is owned by the kubevirt-app HelmRelease (FluxCD drift detection is
    enabled), so changes applied directly to the CR are reverted. Setting the gates as a
    helm user override makes them part of the chart. Must be called after the upload and
    before the apply. The override is removed together with the application on delete.

    Args:
        ssh_connection (SSHConnection): SSH connection to active controller.
        feature_gates (list[str]): Full list of feature gates to enable.
    """
    get_logger().log_info(f"Enabling KubeVirt feature gates via helm override: {feature_gates}")
    set_override = [f"featureGates[{index}]={gate}" for index, gate in enumerate(feature_gates)]
    SystemHelmOverrideKeywords(ssh_connection).helm_override_update_with_list_of_values(
        app_name=APP_NAME,
        chart_name=KUBEVIRT_HELM_CHART,
        namespace=KUBEVIRT_NAMESPACE,
        reuse_values=False,
        set_override=set_override,
    )


def override_helm_with_feature_gates(ssh_connection: SSHConnection) -> None:
    """Enable KubeVirt feature gates by applying the KubeVirt CR.

    Uploads the kubevirt-feature-gates.yaml CR and applies it via kubectl.
    This enables LiveMigration, Macvtap, Snapshot, and CPUManager feature gates.

    Args:
        ssh_connection (SSHConnection): SSH connection to active controller.
    """
    get_logger().log_info("Applying KubeVirt CR with feature gates")
    feature_gates_yaml = "kubevirt-feature-gates.yaml"
    remote_path = f"{KUBEVIRT_VM_DIR}/{feature_gates_yaml}"
    FileKeywords(ssh_connection).create_directory(KUBEVIRT_VM_DIR)
    FileKeywords(ssh_connection).upload_file(
        get_stx_resource_path(f"resources/cloud_platform/containers/kubevirt/{feature_gates_yaml}"),
        remote_path,
    )
    KubectlFileApplyKeywords(ssh_connection).apply_resource_from_yaml(remote_path)


def ensure_cpumanager_enabled(ssh_connection: SSHConnection) -> None:
    """Ensure at least one node has cpumanager=true label.

    First checks if any node already has the label. If not, SSHs to each worker
    node and reads /var/lib/kubelet/cpu_manager_state. If the policy is 'static',
    manually labels the node cpumanager=true. Finally retries until at least one
    node has the label.

    Args:
        ssh_connection (SSHConnection): SSH connection to active controller.

    Raises:
        TimeoutError: If no node gets cpumanager=true within 30 seconds.
    """
    label_keywords = KubectlLabelNodeKeywords(ssh_connection)

    def has_cpumanager_nodes() -> bool:
        """Check if any node has cpumanager=true label."""
        nodes = label_keywords.get_node_names_by_label("cpumanager", "true")
        if nodes:
            get_logger().log_info(f"Nodes with cpumanager=true: {nodes}")
        return bool(nodes)

    if not has_cpumanager_nodes():
        get_logger().log_info("No nodes with cpumanager=true found, checking CPU manager policy on workers")
        workers = SystemHostListKeywords(ssh_connection).get_workers()
        for worker in workers:
            worker_name = worker.get_host_name()
            get_logger().log_info(f"Node {worker_name} has static CPU manager policy, labelling cpumanager=true")
            label_keywords.label_node(worker_name, "cpumanager", "true")

    validate_equals_with_retry(
        function_to_execute=has_cpumanager_nodes,
        expected_value=True,
        validation_description="At least one node should have cpumanager=true label",
        timeout=30,
        polling_sleep_time=5,
    )


def register_unlock_host_finalizer(request: FixtureRequest, host_name: str) -> None:
    """Register a finalizer that unlocks a host if a lock/unlock step leaves it locked.

    A lock -> label-assign -> unlock sequence leaves the host locked when the assign (or the
    unlock) fails part-way, and nothing else recovers it; on AIO-SX that takes the whole platform
    out. Register this BEFORE locking the host so the recovery still runs when the step raises.
    The finalizer is a no-op when the host is already unlocked, and it opens a fresh connection to
    whichever controller is active because a swact may have moved the active role since the host
    was locked.

    Args:
        request (FixtureRequest): Pytest request object for registering teardown.
        host_name (str): Name of the host that is about to be locked.
    """

    def recover_locked_host():
        get_logger().log_teardown_step(f"Ensuring host {host_name} is unlocked")
        SystemHostLockKeywords(LabConnectionKeywords().get_active_controller_ssh()).ensure_host_unlocked(host_name)

    request.addfinalizer(recover_locked_host)


def ensure_kubevirt_cpumanager_enabled(ssh_connection: SSHConnection, request: FixtureRequest) -> None:
    """Ensure the KubeVirt CPU Manager is enabled on a worker node (static-policy flow).

    Stronger variant of ensure_cpumanager_enabled for labs where the KubeVirt-managed
    ``kubevirt.io/cpumanager: "true"`` label (required by a VM with
    ``dedicatedCpuPlacement: true``) is only set by virt-handler once the host kubelet
    runs the ``static`` CPU Manager policy. On this platform that static policy is a host
    configuration enabled via the ``kube-cpu-mgr-policy=static`` platform label, which
    requires a host lock/unlock to take effect.

    This function:
        1. Returns early if a node already reports ``kubevirt.io/cpumanager=true``.
        2. Picks one worker. A worker whose ``kube-cpu-mgr-policy`` is already ``static`` is
           reused without a lock/unlock; otherwise one worker is locked, assigned
           ``kube-cpu-mgr-policy=static``, and unlocked. A worker that is not the active
           controller is preferred (the standby controller on AIO-DX), because the platform
           refuses to lock the active controller. Only one node is changed: the caller runs a
           single VM with dedicated CPUs, so one node is enough.
        3. Waits for the kubelet static policy to be active on that worker.
        4. If the label is not set yet, re-applies the KubeVirt feature gates (virt-handler
           only reports ``kubevirt.io/cpumanager=true`` while the ``CPUManager`` gate is set,
           and the gates were found reset to kubevirt-app's defaults after they had been
           applied), nudges virt-handler (rollout restart), and waits for virt-handler itself
           to set the label. The label is never applied by hand, so a virt-handler detection
           problem fails the test.

    Note:
        On AIO-SX the only controller is also the worker; locking it is disruptive and
        drops SSH, so the connection is re-established after unlock.

        When this function assigns ``kube-cpu-mgr-policy=static`` itself, it registers a
        finalizer that removes the label again (another lock/unlock of that worker), so the
        lab is left as it was found. A worker that already had the static policy is reused
        and left untouched.

    Args:
        ssh_connection (SSHConnection): SSH connection to active controller.
        request (FixtureRequest): Pytest request object for registering the teardown that
            removes the label this function assigned and unlocks any host left locked if a
            lock/label/unlock step fails.

    Raises:
        TimeoutError: If ``kubevirt.io/cpumanager=true`` is not set within the timeout.
    """
    label_keywords = KubectlLabelNodeKeywords(ssh_connection)

    def has_kubevirt_cpumanager_nodes() -> bool:
        """Return True when a node carries kubevirt.io/cpumanager=true."""
        nodes = label_keywords.get_node_names_by_label("kubevirt.io/cpumanager", "true")
        if nodes:
            get_logger().log_info(f"Nodes with kubevirt.io/cpumanager=true: {nodes}")
        return bool(nodes)

    # Fast path: KubeVirt CPU Manager already enabled on some node.
    if has_kubevirt_cpumanager_nodes():
        get_logger().log_info("KubeVirt CPU Manager already enabled (kubevirt.io/cpumanager=true present)")
        return

    # Only one node is needed: the caller runs a single VM with dedicated CPUs. Reuse a worker whose
    # kube-cpu-mgr-policy is already static; otherwise enable it on just one worker, so a lab with
    # many workers is not locked and unlocked host by host.
    host_list = SystemHostListKeywords(ssh_connection)
    worker_names = [worker.get_host_name() for worker in host_list.get_workers()]
    validate_equals(bool(worker_names), True, "The system should have at least one host with the worker subfunction")
    static_workers = []
    for worker_name in worker_names:
        policy = SystemHostLabelKeywords(ssh_connection).get_system_host_label_list(worker_name).get_label_value("kube-cpu-mgr-policy")
        get_logger().log_info(f"{worker_name} kube-cpu-mgr-policy label = {policy}")
        if policy == "static":
            static_workers.append(worker_name)

    if static_workers:
        target_worker = static_workers[0]
        get_logger().log_info(f"{target_worker} already has kube-cpu-mgr-policy=static; no lock/unlock needed")
    else:
        # get_workers() returns every host with the worker subfunction, which on AIO-DX includes the
        # active controller, and the platform refuses to lock the active controller. Prefer a worker
        # that is not active (the standby controller on AIO-DX). On AIO-SX the only controller is
        # also the only worker and is locked directly.
        active_controller = host_list.get_active_controller().get_host_name()
        candidate_workers = [name for name in worker_names if name != active_controller] or worker_names
        target_worker = candidate_workers[0]
        get_logger().log_info(f"Enabling static CPU Manager policy on {target_worker} (lock/unlock required)")
        # Register the recovery before locking so a failed label assign cannot leave the host locked.
        register_unlock_host_finalizer(request, target_worker)

        # Remove the label again in teardown so the test leaves the lab as it found it. Registered
        # after the unlock recovery, so it runs first (pytest runs finalizers in LIFO order) and the
        # recovery still unlocks the host if this removal fails part-way. A fresh connection is
        # used because the lock/unlock below may drop the current one.
        def restore_cpu_manager_policy() -> None:
            get_logger().log_teardown_step(f"Removing kube-cpu-mgr-policy from {target_worker} (lock/unlock)")
            SystemHostLabelKeywords(LabConnectionKeywords().get_active_controller_ssh()).lock_host_remove_labels_and_unlock(target_worker, ["kube-cpu-mgr-policy"])

        request.addfinalizer(restore_cpu_manager_policy)
        SystemHostLabelKeywords(ssh_connection).lock_host_assign_labels_and_unlock(target_worker, ["kube-cpu-mgr-policy=static"])

    # Locking/unlocking the active controller (AIO-SX) drops SSH; re-establish it.
    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()
    label_keywords = KubectlLabelNodeKeywords(ssh_connection)

    # The lock/unlock reboots the controller, which clears the virtctl symlink in
    # /home/sysadmin/bin (virtctl is not on the default PATH after a reboot). Re-establish
    # it so later steps (e.g. 'virtctl console') can run.
    setup_virtctl(ssh_connection)

    # Wait for the kubelet static CPU Manager policy to be active on the chosen worker.
    get_logger().log_info(f"Waiting for kubelet static CPU Manager policy to be active on {target_worker}")
    worker_ssh = LabConnectionKeywords().get_ssh_for_hostname(target_worker)

    def is_static_policy_active() -> bool:
        """Return True when the chosen worker's kubelet CPU Manager policy is 'static'."""
        cpu_manager_state = CatCpuManagerStateKeywords(worker_ssh).get_cpu_manager_state().get_cpu_manager_state_object()
        is_static = cpu_manager_state.get_policy_name() == "static"
        get_logger().log_info(f"Node {target_worker} CPU Manager static policy active: {is_static}")
        return is_static

    validate_equals_with_retry(
        function_to_execute=is_static_policy_active,
        expected_value=True,
        validation_description=f"Node {target_worker} kubelet CPU Manager policy should be 'static'",
        timeout=300,
        polling_sleep_time=10,
    )

    # Nudge virt-handler to re-detect the static policy if the label is not set yet. virt-handler
    # only reports kubevirt.io/cpumanager=true while the KubeVirt CR has the CPUManager feature gate,
    # and the gates applied earlier were found reset to kubevirt-app's defaults (["Snapshot"]),
    # so re-apply them first.
    if not has_kubevirt_cpumanager_nodes():
        override_helm_with_feature_gates(ssh_connection)
        get_logger().log_info("kubevirt.io/cpumanager not set yet; restarting virt-handler to force re-detection")
        rollout_keywords = KubectlRolloutRestartKeywords(ssh_connection)
        rollout_keywords.rollout_restart_daemonset(KUBEVIRT_NAMESPACE, "virt-handler")
        rollout_keywords.rollout_status_daemonset(KUBEVIRT_NAMESPACE, "virt-handler", timeout_seconds=180)

    # Wait for virt-handler itself to set the label; it may do so only some time after its pods
    # are Ready, so poll. The label is not applied by hand, so a virt-handler that never
    # detects the static policy fails here instead of being masked.
    validate_equals_with_retry(
        function_to_execute=has_kubevirt_cpumanager_nodes,
        expected_value=True,
        validation_description=f"virt-handler should set kubevirt.io/cpumanager=true on {target_worker} (kubelet CPU Manager policy is static)",
        timeout=300,
        polling_sleep_time=10,
    )


def verify_vm_dedicated_cpus(ssh_connection: SSHConnection, vm_name: str, expected_cpu_count: int, pod_label: str = None) -> None:
    """
    Verify VM is using dedicated CPU placement with expected number of CPUs.

    Reads the CPU manager state file (/var/lib/kubelet/cpu_manager_state) from
    the host where the VM is running. Looks up the virt-launcher pod UID in the
    entries and validates the dedicated CPU count matches the expected value.

    Example CPU manager state entries::

        {
            "ab12cd34-...": {"compute": "4,36"},       # 2 dedicated CPUs
            "ef56gh78-...": {"compute": "8,40,9,41"}   # 4 dedicated CPUs
        }

    The pod UID is obtained via ``kubectl get pod -l <label> -o jsonpath``,
    then matched against the entries keys. The "compute" container's CPU set
    string (e.g., "4,36") is parsed and its length compared to expected_cpu_count.

    Args:
        ssh_connection (SSHConnection): SSH connection to active controller.
        vm_name (str): Name of the VM.
        expected_cpu_count (int): Expected number of dedicated CPUs.
        pod_label (str): Label selector to find the virt-launcher pod.
            Defaults to 'kubevirt.io/vm={vm_name}'.
    """
    get_logger().log_info(f"Verifying dedicated CPU assignment for VM {vm_name}")

    # Step 1: Get the virt-launcher pod UID using the label selector
    # e.g., kubectl get pod -l kubevirt.io/vm=vm-cirros-2cpus -o jsonpath='{.items[0].metadata.uid}'
    label = pod_label or f"kubevirt.io/vm={vm_name}"
    kubectl_pods = KubectlGetPodsKeywords(ssh_connection)
    pod_uid = kubectl_pods.get_pod_uid_by_label(label)

    # Step 2: SSH to the node where the VMI is running to read CPU manager state
    vmi_node = KubectlGetVmiKeywords(ssh_connection).get_vmi_node(vm_name)
    node_ssh = LabConnectionKeywords().get_ssh_for_hostname(vmi_node)

    # Step 3: Read /var/lib/kubelet/cpu_manager_state from the host
    # This file contains a JSON with "entries" mapping pod UIDs to their CPU assignments
    cpu_manager_output = CatCpuManagerStateKeywords(node_ssh).get_cpu_manager_state()
    cpu_manager_state = cpu_manager_output.get_cpu_manager_state_object()

    # Step 4: Verify the pod UID exists in the CPU manager entries
    # Entries look like: {"<pod-uid>": {"compute": "4,36"}, ...}
    entries = cpu_manager_state.get_entries()
    entries_keys = list(entries.keys())
    validate_list_contains(pod_uid, entries_keys, f"VM {vm_name} should have dedicated CPU entry in CPU manager state")

    # Step 5: Verify the "compute" container has dedicated CPUs assigned
    # e.g., entries["ab12cd34-..."]["compute"] = "4,36" means CPUs 4 and 36 are pinned
    dedicated_cpus = entries[pod_uid].get("compute", "")
    validate_equals(bool(dedicated_cpus), True, f"VM {vm_name} should have dedicated CPUs assigned")

    # Step 6: Parse the CPU range string and verify the count matches expected
    # e.g., "4,36" -> [4, 36] -> len=2, "4-5,36-37" -> [4, 5, 36, 37] -> len=4
    actual_count = len(cpu_manager_state.parse_cpu_range(dedicated_cpus))
    validate_equals(actual_count, expected_cpu_count, f"VM {vm_name} CPU count (CPUs: {dedicated_cpus})")

    get_logger().log_info(f"VM {vm_name} is correctly pinned to {actual_count} dedicated CPUs: {dedicated_cpus}")


@mark.p1
def test_kubevirt_upload_apply_delete(request: FixtureRequest):
    """
    Test kubevirt application upload, apply and delete.

    Test Steps:
        - Cleanup kubevirt application
        - Upload and Apply kubevirt application
        - Reapply the application
        - Verify pods are running
        - Remove and delete the application
        - Verify kubevirt HelmChart is removed
    """
    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()

    get_logger().log_setup_step("Cleanup kubevirt application")
    cleanup_kubevirt_environment(ssh_connection)

    def cleanup():
        get_logger().log_teardown_step("Removing kubevirt application if not already removed")
        cleanup_kubevirt_environment(ssh_connection)

    request.addfinalizer(cleanup)

    get_logger().log_setup_step("Setting up kubevirt environment")
    setup_kubevirt_environment(ssh_connection)

    get_logger().log_test_case_step(f"Reapplying {APP_NAME} application")
    system_app_apply = SystemApplicationApplyKeywords(ssh_connection)
    system_app_apply.system_application_apply(APP_NAME)

    get_logger().log_test_case_step("Verifying kubevirt pods are running after reapply")
    kubectl_pods = KubectlGetPodsKeywords(ssh_connection)
    kubectl_pods.wait_for_pods_to_reach_status(expected_status="Running", pod_names=CDI_EXPECTED_PODS, namespace=CDI_NAMESPACE, timeout=120)
    kubectl_pods.wait_for_pods_to_reach_status(expected_status="Running", pod_names=KUBEVIRT_EXPECTED_PODS, namespace=KUBEVIRT_NAMESPACE, timeout=120)

    get_logger().log_test_case_step("Removing kubevirt application")
    cleanup_kubevirt_environment(ssh_connection)

    get_logger().log_test_case_step("Verifying kubevirt HelmChart is removed")
    verify_kubevirt_helmchart_removed(ssh_connection)


@mark.p2
@mark.lab_has_standby_controller
def test_launch_vm_after_lock_unlock_multinode(request: FixtureRequest):
    """
    Test launching VM and verify it works after lock/unlock of standby.

    Test Steps:
        - Setup kubevirt environment
        - Get standby controller name
        - Create VM YAML with nodeSelector for standby
        - Deploy VM on standby controller
        - Verify VM and VMI are running on standby
        - Login to VM via virtctl console
        - Lock standby controller
        - Verify VM is stopped after lock
        - Unlock standby controller
        - Verify VM and VMI are still running after unlock
        - Login to VM via virtctl console after unlock
    """
    vm_name = "vm-cirros"
    vm_yaml_template = "cirros-vm-containerdisk-nodeselector.yaml.j2"
    remote_yaml_path = f"{KUBEVIRT_VM_DIR}/vm-cirros-standby.yaml"

    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()

    get_logger().log_setup_step("Cleanup kubevirt environment")
    cleanup_kubevirt_environment(ssh_connection)

    kubectl_vm = KubectlGetVmKeywords(ssh_connection)
    kubectl_vmi = KubectlGetVmiKeywords(ssh_connection)
    system_host_lock = SystemHostLockKeywords(ssh_connection)
    system_host_list = SystemHostListKeywords(ssh_connection)

    get_logger().log_setup_step("Getting standby controller")
    standby_name = system_host_list.get_standby_controller().get_host_name()
    get_logger().log_info(f"Standby controller is {standby_name}")

    def cleanup():
        get_logger().log_teardown_step(f"Deleting VM {vm_name}")
        KubectlDeleteVmKeywords(ssh_connection).delete_vm(vm_name, ignore_not_found=True)

        get_logger().log_teardown_step("Cleaning up remote VM directory")
        FileKeywords(ssh_connection).delete_directory(KUBEVIRT_VM_DIR)

        get_logger().log_teardown_step(f"Unlocking {standby_name} if locked")
        if system_host_lock.is_host_locked(standby_name):
            system_host_lock.unlock_host(standby_name)

        get_logger().log_teardown_step("Cleaning up kubevirt environment")
        cleanup_kubevirt_environment(ssh_connection)

    request.addfinalizer(cleanup)

    get_logger().log_setup_step("Setting up kubevirt environment")
    setup_kubevirt_environment(ssh_connection)

    get_logger().log_test_case_step(f"Creating VM YAML with nodeSelector for {standby_name}")
    file_keywords = FileKeywords(ssh_connection)
    file_keywords.create_directory(KUBEVIRT_VM_DIR)
    YamlKeywords(ssh_connection).generate_yaml_file_from_template(
        get_stx_resource_path(f"resources/cloud_platform/containers/kubevirt/{vm_yaml_template}"),
        {"node_name": standby_name},
        "vm-cirros-standby.yaml",
        KUBEVIRT_VM_DIR,
    )

    get_logger().log_test_case_step(f"Deploying VM {vm_name} on {standby_name}")
    KubectlFileApplyKeywords(ssh_connection).apply_resource_from_yaml(remote_yaml_path)

    get_logger().log_test_case_step(f"Verifying VM and VMI {vm_name} are running on {standby_name}")
    kubectl_vm.wait_for_vm_status(vm_name, "Running", timeout=120)
    kubectl_vmi.wait_for_vmi_status(vm_name, "Running", timeout=120)
    vm_host = kubectl_vmi.get_vmi_node(vm_name)
    validate_equals(vm_host, standby_name, f"VM should be running on {standby_name}")

    get_logger().log_test_case_step(f"Logging into VM {vm_name} via virtctl console")
    VirtctlKeywords(ssh_connection).wait_for_login_prompt(vm_name)
    VirtctlKeywords(ssh_connection).login_to_vm(vm_name, "cirros", "gocubsgo")

    get_logger().log_test_case_step(f"Locking standby controller {standby_name}")
    system_host_lock.lock_host(standby_name)

    get_logger().log_test_case_step(f"Verifying VM {vm_name} is stopped after lock")
    kubectl_vm.wait_for_vm_status(vm_name, "ErrorUnschedulable", timeout=240)

    get_logger().log_test_case_step(f"Unlocking standby controller {standby_name}")
    system_host_lock.unlock_host(standby_name)

    get_logger().log_test_case_step(f"Verifying VM and VMI {vm_name} are still running after unlock")
    kubectl_vm.wait_for_vm_status(vm_name, "Running", timeout=60)
    kubectl_vmi.wait_for_vmi_status(vm_name, "Running", timeout=60)

    get_logger().log_test_case_step(f"Logging into VM {vm_name} via virtctl console after unlock")
    VirtctlKeywords(ssh_connection).wait_for_login_prompt(vm_name)
    VirtctlKeywords(ssh_connection).login_to_vm(vm_name, "cirros", "gocubsgo")


@mark.p2
@mark.lab_has_min_2_compute
def test_launch_vm_after_lock_unlock_compute(request: FixtureRequest):
    """
    Test launching VM on compute and verify it works after lock/unlock.

    Test Steps:
        - Setup kubevirt environment
        - Create registry secret and patch default service account for image pulls
        - Get compute hostnames and generate VM YAML with node affinity
        - Deploy VM with nodeAffinity targeting compute nodes
        - Verify VM and VMI are running on a compute node
        - Login to VM via virtctl console
        - Lock the compute node hosting the VM
        - Verify VM migrates to another compute and is still running
        - Unlock the compute node
        - Verify VM and VMI are still running after unlock
        - Login to VM via virtctl console after unlock
    """
    vm_name = "vm-cirros-1"
    vm_yaml_resource = "resources/cloud_platform/containers/kubevirt/cirros-vm-containerdisk-compute.yaml"
    vm_namespace = "default"

    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()

    get_logger().log_setup_step("Cleanup kubevirt environment")
    cleanup_kubevirt_environment(ssh_connection)

    kubectl_vm = KubectlGetVmKeywords(ssh_connection)
    kubectl_vmi = KubectlGetVmiKeywords(ssh_connection)
    system_host_lock = SystemHostLockKeywords(ssh_connection)

    locked_compute = None

    def cleanup():
        get_logger().log_teardown_step(f"Deleting VM {vm_name}")
        KubectlDeleteVmKeywords(ssh_connection).delete_vm(vm_name, ignore_not_found=True)

        get_logger().log_teardown_step("Cleaning up remote VM directory")
        FileKeywords(ssh_connection).delete_directory(KUBEVIRT_VM_DIR)

        if locked_compute and system_host_lock.is_host_locked(locked_compute):
            get_logger().log_teardown_step(f"Unlocking {locked_compute}")
            system_host_lock.unlock_host(locked_compute)

        get_logger().log_teardown_step("Cleaning up kubevirt environment")
        cleanup_kubevirt_environment(ssh_connection)

    request.addfinalizer(cleanup)

    get_logger().log_setup_step("Setting up kubevirt environment")
    setup_kubevirt_environment(ssh_connection)

    get_logger().log_setup_step("Creating registry secret for image pulls")
    setup_registry_secret(ssh_connection, request, vm_namespace)

    get_logger().log_test_case_step("Getting compute hostnames for node affinity")
    computes = SystemHostListKeywords(ssh_connection).get_computes()
    compute_names = [compute.get_host_name() for compute in computes]
    get_logger().log_info(f"Compute hostnames for VM affinity: {compute_names}")

    get_logger().log_test_case_step("Generating VM YAML from template and uploading to remote host")
    file_keywords = FileKeywords(ssh_connection)
    file_keywords.create_directory(KUBEVIRT_VM_DIR)
    yaml_keywords = YamlKeywords(ssh_connection)
    remote_yaml_path = yaml_keywords.generate_yaml_file_from_template(
        template_file=get_stx_resource_path(vm_yaml_resource),
        replacement_dictionary={"compute_hostnames": compute_names},
        target_file_name="cirros-vm-containerdisk-compute.yaml",
        target_remote_location=KUBEVIRT_VM_DIR,
    )

    get_logger().log_test_case_step(f"Deploying VM {vm_name}")
    KubectlFileApplyKeywords(ssh_connection).apply_resource_from_yaml(remote_yaml_path)

    get_logger().log_test_case_step(f"Verifying VM and VMI {vm_name} are running on a compute node")
    kubectl_vm.wait_for_vm_status(vm_name, "Running", timeout=120)
    kubectl_vmi.wait_for_vmi_status(vm_name, "Running", timeout=120)
    initial_node = kubectl_vmi.get_vmi_node(vm_name)
    get_logger().log_info(f"VM {vm_name} is running on {initial_node}")

    get_logger().log_test_case_step(f"Logging into VM {vm_name} via virtctl console")
    VirtctlKeywords(ssh_connection).login_to_vm(vm_name, "cirros", "gocubsgo")

    get_logger().log_test_case_step(f"Locking compute node {initial_node}")
    locked_compute = initial_node
    system_host_lock.lock_host(initial_node)

    get_logger().log_test_case_step(f"Verifying VM {vm_name} migrated away from {initial_node}")
    new_node = kubectl_vmi.wait_for_vmi_node_change(vm_name, initial_node, timeout=240)
    get_logger().log_info(f"VM migrated to {new_node}")

    get_logger().log_test_case_step(f"Verifying VM and VMI {vm_name} are still running after migration")
    kubectl_vm.wait_for_vm_status(vm_name, "Running", timeout=120)
    kubectl_vmi.wait_for_vmi_status(vm_name, "Running", timeout=120)

    get_logger().log_test_case_step(f"Unlocking compute node {initial_node}")
    system_host_lock.unlock_host(initial_node)
    locked_compute = None

    get_logger().log_test_case_step(f"Verifying VM and VMI {vm_name} are still running after unlock")
    kubectl_vm.wait_for_vm_status(vm_name, "Running", timeout=60)
    kubectl_vmi.wait_for_vmi_status(vm_name, "Running", timeout=60)

    get_logger().log_test_case_step(f"Verifying VM {vm_name} console is accessible after unlock")
    VirtctlKeywords(ssh_connection).verify_vm_console_accessible(vm_name)


@mark.p2
@mark.lab_is_simplex
def test_launch_vm_after_lock_unlock(request: FixtureRequest):
    """
    Test launching a VM and verify it keeps running across a lock/unlock of the node.

    This test targets simplex (AIO-SX) systems where there is only one node.
    On AIO-SX, locking the host does NOT stop a running KubeVirt VM: the
    virt-launcher pod tolerates the 'services=disabled:NoExecute' taint applied
    on lock, so the VM stays in the Running state and remains accessible. This
    test asserts that behavior rather than expecting the VM to become
    unschedulable.

    Test Steps:
        - Setup kubevirt environment
        - Create registry secret for image pulls
        - Deploy VM on the active controller with nodeSelector
        - Verify VM and VMI are running on the node
        - Login to VM via virtctl console
        - Lock the node
        - Verify VM and VMI stay Running after lock
        - Verify VM console is still accessible while the node is locked
        - Unlock the node
        - Verify kubevirt application is in applied state after unlock
        - Verify kubevirt pods are running after unlock
        - Verify VM and VMI are still Running after unlock
        - Verify VM console is accessible after unlock
    """
    vm_name = "vm-cirros"
    vm_yaml_template = "cirros-vm-containerdisk-nodeselector.yaml.j2"
    remote_yaml_path = f"{KUBEVIRT_VM_DIR}/vm-cirros-node.yaml"
    vm_namespace = "default"

    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()

    get_logger().log_setup_step("Cleanup kubevirt environment")
    cleanup_kubevirt_environment(ssh_connection)

    target_node = SystemHostListKeywords(ssh_connection).get_active_controller().get_host_name()
    get_logger().log_info(f"Target node is {target_node}")

    system_host_lock = SystemHostLockKeywords(ssh_connection)
    kubectl_vm = KubectlGetVmKeywords(ssh_connection)
    kubectl_vmi = KubectlGetVmiKeywords(ssh_connection)

    def cleanup():
        new_ssh = LabConnectionKeywords().get_active_controller_ssh()

        get_logger().log_teardown_step(f"Unlocking {target_node} if locked")
        lock_kw = SystemHostLockKeywords(new_ssh)
        if lock_kw.is_host_locked(target_node):
            lock_kw.unlock_host(target_node)

        get_logger().log_teardown_step(f"Deleting VM {vm_name}")
        KubectlDeleteVmKeywords(new_ssh).delete_vm(vm_name, ignore_not_found=True)

        get_logger().log_teardown_step("Cleaning up remote VM directory")
        FileKeywords(new_ssh).delete_directory(KUBEVIRT_VM_DIR)

        get_logger().log_teardown_step("Cleaning up kubevirt environment")
        cleanup_kubevirt_environment(new_ssh)

    request.addfinalizer(cleanup)

    get_logger().log_setup_step("Setting up kubevirt environment")
    setup_kubevirt_environment(ssh_connection)

    get_logger().log_setup_step("Creating registry secret for image pulls")
    setup_registry_secret(ssh_connection, request, vm_namespace)

    get_logger().log_test_case_step(f"Creating VM YAML with nodeSelector for {target_node}")
    FileKeywords(ssh_connection).create_directory(KUBEVIRT_VM_DIR)
    YamlKeywords(ssh_connection).generate_yaml_file_from_template(
        get_stx_resource_path(f"resources/cloud_platform/containers/kubevirt/{vm_yaml_template}"),
        {"node_name": target_node},
        "vm-cirros-node.yaml",
        KUBEVIRT_VM_DIR,
    )

    get_logger().log_test_case_step(f"Deploying VM {vm_name} on {target_node}")
    KubectlFileApplyKeywords(ssh_connection).apply_resource_from_yaml(remote_yaml_path)

    get_logger().log_test_case_step(f"Verifying VM and VMI {vm_name} are running on {target_node}")
    kubectl_vm.wait_for_vm_status(vm_name, "Running", timeout=120)
    kubectl_vmi.wait_for_vmi_status(vm_name, "Running", timeout=120)
    vm_host = kubectl_vmi.get_vmi_node(vm_name)
    validate_equals(vm_host, target_node, f"VM should be running on {target_node}")

    get_logger().log_test_case_step(f"Logging into VM {vm_name} via virtctl console")
    VirtctlKeywords(ssh_connection).login_to_vm(vm_name, "cirros", "gocubsgo")

    get_logger().log_test_case_step(f"Locking node {target_node}")
    system_host_lock.lock_host(target_node)

    # On AIO-SX the virt-launcher pod tolerates the 'services=disabled:NoExecute'
    # taint applied on lock, so the VM is NOT evicted and stays Running (and
    # accessible) while the node is locked.
    get_logger().log_test_case_step(f"Verifying VM and VMI {vm_name} stay Running after lock")
    kubectl_vm.wait_for_vm_status(vm_name, "Running", timeout=120)
    kubectl_vmi.wait_for_vmi_status(vm_name, "Running", timeout=120)

    get_logger().log_test_case_step(f"Verifying VM {vm_name} console is accessible while node is locked")
    VirtctlKeywords(ssh_connection).verify_vm_console_accessible(vm_name)

    get_logger().log_test_case_step(f"Unlocking node {target_node}")
    system_host_lock.unlock_host(target_node)

    get_logger().log_test_case_step(f"Verifying {APP_NAME} is in applied state after unlock")
    SystemApplicationListKeywords(ssh_connection).validate_app_status(APP_NAME, "applied", timeout=60)

    get_logger().log_test_case_step("Verifying kubevirt pods are running after unlock")
    kubectl_pods = KubectlGetPodsKeywords(ssh_connection)
    kubectl_pods.wait_for_pods_to_reach_status(expected_status="Running", pod_names=CDI_EXPECTED_PODS, namespace=CDI_NAMESPACE, timeout=120)
    kubectl_pods.wait_for_pods_to_reach_status(expected_status="Running", pod_names=KUBEVIRT_EXPECTED_PODS, namespace=KUBEVIRT_NAMESPACE, timeout=120)

    get_logger().log_test_case_step(f"Verifying VM and VMI {vm_name} are still Running after unlock")
    kubectl_vm.wait_for_vm_status(vm_name, "Running", timeout=300)
    kubectl_vmi.wait_for_vmi_status(vm_name, "Running", timeout=120)

    get_logger().log_test_case_step(f"Verifying VM {vm_name} console is accessible after unlock")
    VirtctlKeywords(ssh_connection).verify_vm_console_accessible(vm_name)


@mark.p2
@mark.lab_has_standby_controller
def test_verify_vm_after_swact(request: FixtureRequest):
    """
    Test launching VM on active controller and verify it works after swact.

    Args:
        request (FixtureRequest): Pytest fixture request for teardown registration.

    Test Steps:
        - Setup kubevirt environment
        - Create registry secret for image pulls
        - Deploy VM with nodeSelector for active controller
        - Verify VM is running on active controller
        - Perform swact
        - Reconnect SSH to new active controller
        - Verify kubevirt application is in applied state after swact
        - Verify kubevirt pods are running after swact
        - Verify VM continues running after swact
    """
    vm_name = "vm-cirros"
    vm_yaml_template = "cirros-vm-containerdisk-nodeselector.yaml.j2"
    remote_yaml_path = f"{KUBEVIRT_VM_DIR}/vm-cirros-active.yaml"
    vm_namespace = "default"

    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()

    get_logger().log_setup_step("Cleanup kubevirt environment")
    cleanup_kubevirt_environment(ssh_connection)

    get_logger().log_setup_step("Getting active controller")
    active_name = SystemHostListKeywords(ssh_connection).get_active_controller().get_host_name()
    get_logger().log_info(f"Active controller is {active_name}")

    def cleanup():
        new_ssh = LabConnectionKeywords().get_active_controller_ssh()

        get_logger().log_teardown_step(f"Deleting VM {vm_name}")
        KubectlDeleteVmKeywords(new_ssh).delete_vm(vm_name, ignore_not_found=True)

        get_logger().log_teardown_step("Cleaning up remote VM directory")
        FileKeywords(new_ssh).delete_directory(KUBEVIRT_VM_DIR)

        get_logger().log_teardown_step("Cleaning up kubevirt environment")
        cleanup_kubevirt_environment(new_ssh)

        get_logger().log_teardown_step(f"Swacting back to original active controller {active_name}")
        current_active = SystemHostListKeywords(new_ssh).get_active_controller().get_host_name()
        if current_active != active_name:
            SystemHostSwactKeywords(new_ssh).host_swact()

    request.addfinalizer(cleanup)

    get_logger().log_setup_step("Setting up kubevirt environment")
    setup_kubevirt_environment(ssh_connection)

    get_logger().log_setup_step("Creating registry secret for image pulls")
    setup_registry_secret(ssh_connection, request, vm_namespace)

    get_logger().log_test_case_step(f"Creating VM YAML with nodeSelector for {active_name}")
    FileKeywords(ssh_connection).create_directory(KUBEVIRT_VM_DIR)
    YamlKeywords(ssh_connection).generate_yaml_file_from_template(
        get_stx_resource_path(f"resources/cloud_platform/containers/kubevirt/{vm_yaml_template}"),
        {"node_name": active_name},
        "vm-cirros-active.yaml",
        KUBEVIRT_VM_DIR,
    )

    get_logger().log_test_case_step(f"Deploying VM {vm_name} on active controller {active_name}")
    KubectlFileApplyKeywords(ssh_connection).apply_resource_from_yaml(remote_yaml_path)

    get_logger().log_test_case_step(f"Verifying VM {vm_name} is running on {active_name}")
    kubectl_vm = KubectlGetVmKeywords(ssh_connection)
    kubectl_vmi = KubectlGetVmiKeywords(ssh_connection)
    kubectl_vm.wait_for_vm_status(vm_name, "Running", timeout=120)
    kubectl_vmi.wait_for_vmi_status(vm_name, "Running", timeout=120)
    vm_host = kubectl_vmi.get_vmi_node(vm_name)
    validate_equals(vm_host, active_name, f"VM should be running on {active_name}")

    get_logger().log_test_case_step("Performing swact")
    SystemHostSwactKeywords(ssh_connection).host_swact()

    get_logger().log_test_case_step("Reconnecting to new active controller after swact")
    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()
    kubectl_vm = KubectlGetVmKeywords(ssh_connection)
    kubectl_vmi = KubectlGetVmiKeywords(ssh_connection)

    get_logger().log_test_case_step(f"Verifying {APP_NAME} is in applied state after swact")
    SystemApplicationListKeywords(ssh_connection).validate_app_status(APP_NAME, "applied", timeout=30)

    get_logger().log_test_case_step("Verifying kubevirt pods are running after swact")
    kubectl_pods = KubectlGetPodsKeywords(ssh_connection)
    kubectl_pods.wait_for_pods_to_reach_status(expected_status="Running", pod_names=CDI_EXPECTED_PODS, namespace=CDI_NAMESPACE, timeout=120)
    kubectl_pods.wait_for_pods_to_reach_status(expected_status="Running", pod_names=KUBEVIRT_EXPECTED_PODS, namespace=KUBEVIRT_NAMESPACE, timeout=120)

    get_logger().log_test_case_step(f"Verifying VM {vm_name} is running after swact")
    kubectl_vm.wait_for_vm_status(vm_name, "Running", timeout=240)
    kubectl_vmi.wait_for_vmi_status(vm_name, "Running", timeout=120)

    get_logger().log_test_case_step(f"Verifying VM {vm_name} is still on original node {active_name}")
    vm_node_after_swact = kubectl_vmi.get_vmi_node(vm_name)
    get_logger().log_info(f"VM {vm_name} is running on {vm_node_after_swact}")
    validate_equals(vm_node_after_swact, active_name, f"VM should remain on {active_name} after swact")


@mark.p2
@mark.lab_has_min_2_compute
def test_launch_vm_after_reboot_compute(request: FixtureRequest):
    """
    Test launching VM on compute and verify it works after compute reboot.

    Args:
        request (FixtureRequest): Pytest fixture request for teardown registration.

    Test Steps:
        - Setup kubevirt environment
        - Create registry secret for image pulls
        - Get compute hostnames and generate VM YAML with node affinity
        - Deploy VM with nodeAffinity targeting compute nodes
        - Verify VM and VMI are running on a compute node
        - Login to VM via virtctl console
        - Force reboot the compute node hosting the VM
        - Verify VM migrates to another compute
        - Verify VM and VMI are running after migration
        - Wait for rebooted compute to come back online
        - Verify kubevirt application is in applied state after reboot
        - Verify kubevirt pods are running after reboot
        - Verify VM console is accessible after reboot
    """
    vm_name = "vm-cirros-1"
    vm_yaml_resource = "resources/cloud_platform/containers/kubevirt/cirros-vm-containerdisk-compute.yaml"
    vm_namespace = "default"

    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()

    get_logger().log_setup_step("Cleanup kubevirt environment")
    cleanup_kubevirt_environment(ssh_connection)

    kubectl_vm = KubectlGetVmKeywords(ssh_connection)
    kubectl_vmi = KubectlGetVmiKeywords(ssh_connection)
    system_host_list = SystemHostListKeywords(ssh_connection)
    system_host_lock = SystemHostLockKeywords(ssh_connection)

    rebooted_compute = None

    def cleanup():
        if rebooted_compute and not system_host_lock.is_host_unlocked(rebooted_compute):
            get_logger().log_teardown_step(f"Waiting for {rebooted_compute} to come back online")
            system_host_lock.wait_for_host_unlocked(rebooted_compute)

        get_logger().log_teardown_step(f"Deleting VM {vm_name}")
        KubectlDeleteVmKeywords(ssh_connection).delete_vm(vm_name, ignore_not_found=True)

        get_logger().log_teardown_step("Cleaning up remote VM directory")
        FileKeywords(ssh_connection).delete_directory(KUBEVIRT_VM_DIR)

        get_logger().log_teardown_step("Cleaning up kubevirt environment")
        cleanup_kubevirt_environment(ssh_connection)

    request.addfinalizer(cleanup)

    get_logger().log_setup_step("Setting up kubevirt environment")
    setup_kubevirt_environment(ssh_connection)

    get_logger().log_setup_step("Creating registry secret for image pulls")
    setup_registry_secret(ssh_connection, request, vm_namespace)

    get_logger().log_test_case_step("Getting compute hostnames for node affinity")
    computes = system_host_list.get_computes()
    compute_names = [compute.get_host_name() for compute in computes]
    get_logger().log_info(f"Compute hostnames for VM affinity: {compute_names}")

    get_logger().log_test_case_step("Generating VM YAML from template and uploading to remote host")
    file_keywords = FileKeywords(ssh_connection)
    file_keywords.create_directory(KUBEVIRT_VM_DIR)
    yaml_keywords = YamlKeywords(ssh_connection)
    remote_yaml_path = yaml_keywords.generate_yaml_file_from_template(
        template_file=get_stx_resource_path(vm_yaml_resource),
        replacement_dictionary={"compute_hostnames": compute_names},
        target_file_name="cirros-vm-containerdisk-compute.yaml",
        target_remote_location=KUBEVIRT_VM_DIR,
    )

    get_logger().log_test_case_step(f"Deploying VM {vm_name}")
    KubectlFileApplyKeywords(ssh_connection).apply_resource_from_yaml(remote_yaml_path)

    get_logger().log_test_case_step(f"Verifying VM and VMI {vm_name} are running on a compute node")
    kubectl_vm.wait_for_vm_status(vm_name, "Running", timeout=120)
    kubectl_vmi.wait_for_vmi_status(vm_name, "Running", timeout=120)
    initial_node = kubectl_vmi.get_vmi_node(vm_name)
    get_logger().log_info(f"VM {vm_name} is running on {initial_node}")

    get_logger().log_test_case_step(f"Logging into VM {vm_name} via virtctl console")
    VirtctlKeywords(ssh_connection).login_to_vm(vm_name, "cirros", "gocubsgo")

    get_logger().log_test_case_step(f"Rebooting compute node {initial_node}")
    rebooted_compute = initial_node
    compute_ssh = LabConnectionKeywords().get_ssh_for_hostname(initial_node)
    pre_uptime = system_host_list.get_uptime(initial_node)
    SystemHostRebootKeywords(compute_ssh).host_force_reboot()

    get_logger().log_test_case_step(f"Verifying VM {vm_name} migrated away from {initial_node}")
    new_node = kubectl_vmi.wait_for_vmi_node_change(vm_name, initial_node, timeout=240)
    get_logger().log_info(f"VM {vm_name} migrated to {new_node}")

    get_logger().log_test_case_step(f"Verifying VM and VMI {vm_name} are running after migration")
    kubectl_vm.wait_for_vm_status(vm_name, "Running", timeout=120)
    kubectl_vmi.wait_for_vmi_status(vm_name, "Running", timeout=120)

    get_logger().log_test_case_step(f"Waiting for compute {initial_node} to complete reboot")
    reboot_success = SystemHostRebootKeywords(ssh_connection).wait_for_force_reboot(initial_node, pre_uptime)
    validate_equals(reboot_success, True, f"{initial_node} should reboot successfully")

    get_logger().log_test_case_step(f"Verifying {APP_NAME} is in applied state after reboot")
    SystemApplicationListKeywords(ssh_connection).validate_app_status(APP_NAME, "applied", timeout=30)

    get_logger().log_test_case_step("Verifying kubevirt pods are running after reboot")
    kubectl_pods = KubectlGetPodsKeywords(ssh_connection)
    kubectl_pods.wait_for_pods_to_reach_status(expected_status="Running", pod_names=CDI_EXPECTED_PODS, namespace=CDI_NAMESPACE, timeout=120)
    kubectl_pods.wait_for_pods_to_reach_status(expected_status="Running", pod_names=KUBEVIRT_EXPECTED_PODS, namespace=KUBEVIRT_NAMESPACE, timeout=120)

    get_logger().log_test_case_step(f"Verifying VM {vm_name} console is accessible after reboot")
    VirtctlKeywords(ssh_connection).verify_vm_console_accessible(vm_name)


@mark.p2
def test_launch_vm_after_reboot(request: FixtureRequest):
    """
    Test launching VM and verify it recovers after rebooting the node.

    Test Steps:
        - Setup kubevirt environment
        - Create registry secret for image pulls
        - Deploy VM on the active controller
        - Verify VM and VMI are running
        - Login to VM via virtctl console
        - Force reboot the node hosting the VM
        - Wait for node to come back online
        - Verify kubevirt application is in applied state after reboot
        - Verify kubevirt pods are running after reboot
        - Verify VM recovers and reaches Running state
        - Verify VM console is accessible after reboot
    """
    vm_name = "vm-cirros"
    vm_yaml_template = "cirros-vm-containerdisk-nodeselector.yaml.j2"
    remote_yaml_path = f"{KUBEVIRT_VM_DIR}/vm-cirros-node.yaml"
    vm_namespace = "default"

    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()

    get_logger().log_setup_step("Cleanup kubevirt environment")
    cleanup_kubevirt_environment(ssh_connection)

    target_node = SystemHostListKeywords(ssh_connection).get_active_controller().get_host_name()
    get_logger().log_info(f"Target node is {target_node}")

    def cleanup():
        get_logger().log_teardown_step(f"Deleting VM {vm_name}")
        new_ssh = LabConnectionKeywords().get_active_controller_ssh()
        KubectlDeleteVmKeywords(new_ssh).delete_vm(vm_name, ignore_not_found=True)

        get_logger().log_teardown_step("Cleaning up remote VM directory")
        FileKeywords(new_ssh).delete_directory(KUBEVIRT_VM_DIR)

        get_logger().log_teardown_step("Cleaning up kubevirt environment")
        cleanup_kubevirt_environment(new_ssh)

    request.addfinalizer(cleanup)

    get_logger().log_setup_step("Setting up kubevirt environment")
    setup_kubevirt_environment(ssh_connection)

    get_logger().log_setup_step("Creating registry secret for image pulls")
    setup_registry_secret(ssh_connection, request, vm_namespace)

    get_logger().log_test_case_step(f"Creating VM YAML with nodeSelector for {target_node}")
    FileKeywords(ssh_connection).create_directory(KUBEVIRT_VM_DIR)
    YamlKeywords(ssh_connection).generate_yaml_file_from_template(
        get_stx_resource_path(f"resources/cloud_platform/containers/kubevirt/{vm_yaml_template}"),
        {"node_name": target_node},
        "vm-cirros-node.yaml",
        KUBEVIRT_VM_DIR,
    )

    get_logger().log_test_case_step(f"Deploying VM {vm_name} on {target_node}")
    KubectlFileApplyKeywords(ssh_connection).apply_resource_from_yaml(remote_yaml_path)

    get_logger().log_test_case_step(f"Verifying VM and VMI {vm_name} are running")
    kubectl_vm = KubectlGetVmKeywords(ssh_connection)
    kubectl_vmi = KubectlGetVmiKeywords(ssh_connection)
    kubectl_vm.wait_for_vm_status(vm_name, "Running", timeout=120)
    kubectl_vmi.wait_for_vmi_status(vm_name, "Running", timeout=120)
    vm_host = kubectl_vmi.get_vmi_node(vm_name)
    validate_equals(vm_host, target_node, f"VM should be running on {target_node}")

    get_logger().log_test_case_step(f"Logging into VM {vm_name} via virtctl console")
    VirtctlKeywords(ssh_connection).wait_for_login_prompt(vm_name)
    VirtctlKeywords(ssh_connection).login_to_vm(vm_name, "cirros", "gocubsgo")

    get_logger().log_test_case_step(f"Rebooting node {target_node}")
    pre_uptime = SystemHostListKeywords(ssh_connection).get_uptime(target_node)
    # The connection goes through the floating OAM IP to the active controller. The
    # interactive host_force_reboot() leaves a prompt thread that re-sends 'reboot -f'
    # on reconnect, which reached the new active controller and then this node again
    # during the console check. Send the reboot once over a non-interactive channel.
    SystemHostRebootKeywords(ssh_connection).host_force_reboot_no_wait_non_interactive()

    get_logger().log_test_case_step(f"Waiting for {target_node} to come back online after reboot")
    reboot_success = SystemHostRebootKeywords(ssh_connection).wait_for_force_reboot(target_node, pre_uptime)
    validate_equals(reboot_success, True, f"{target_node} should reboot successfully")

    get_logger().log_test_case_step(f"Verifying {APP_NAME} is in applied state after reboot")
    SystemApplicationListKeywords(ssh_connection).validate_app_status(APP_NAME, "applied", timeout=60)

    get_logger().log_test_case_step("Verifying kubevirt pods are running after reboot")
    kubectl_pods = KubectlGetPodsKeywords(ssh_connection)
    kubectl_pods.wait_for_pods_to_reach_status(expected_status="Running", pod_names=CDI_EXPECTED_PODS, namespace=CDI_NAMESPACE, timeout=120)
    kubectl_pods.wait_for_pods_to_reach_status(expected_status="Running", pod_names=KUBEVIRT_EXPECTED_PODS, namespace=KUBEVIRT_NAMESPACE, timeout=120)

    get_logger().log_test_case_step(f"Verifying VM {vm_name} recovers and reaches Running state after reboot")
    kubectl_vm.wait_for_vm_status(vm_name, "Running", timeout=300)
    kubectl_vmi.wait_for_vmi_status(vm_name, "Running", timeout=120)

    get_logger().log_test_case_step(f"Verifying VM {vm_name} console is accessible after reboot")
    VirtctlKeywords(ssh_connection).wait_for_login_prompt(vm_name)
    VirtctlKeywords(ssh_connection).login_to_vm(vm_name, "cirros", "gocubsgo")


@mark.p2
def test_launch_vm_with_affinity(request: FixtureRequest):
    """
    Test launching a VM with nodeSelector and pod affinity/anti-affinity rules.

    Labels a worker node with cpu=slow and storage=fast, creates a helper pod
    with security=S1 on that node to satisfy podAffinity, then deploys a VM
    with nodeSelector and affinity rules. Verifies the VM is scheduled on the
    labelled node alongside the S1 pod.

    Args:
        request (FixtureRequest): Pytest fixture request for teardown registration.

    Test Steps:
        - Cleanup kubevirt environment
        - Get a worker node to label
        - Setup kubevirt environment
        - Create registry secret for image pulls
        - Label worker node with cpu=slow and storage=fast
        - Create helper pod with security=S1 label on the target node
        - Deploy VM with nodeSelector and podAffinity/podAntiAffinity rules
        - Verify VM is running on the labelled node
        - Login to VM via virtctl console
    """
    vm_name = "vm-cirros-affinity"
    vm_yaml_template = "cirros-vm-affinity.yaml.j2"
    remote_yaml_path = f"{KUBEVIRT_VM_DIR}/vm-cirros-affinity.yaml"
    vm_namespace = "default"
    helper_pod_name = "affinity-s1-pod"

    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()

    get_logger().log_setup_step("Cleanup kubevirt environment")
    cleanup_kubevirt_environment(ssh_connection)

    get_logger().log_setup_step("Getting a worker node to label")
    workers = SystemHostListKeywords(ssh_connection).get_workers()
    target_node = workers[0].get_host_name()
    get_logger().log_info(f"Target node for affinity: {target_node}")

    label_keywords = KubectlLabelNodeKeywords(ssh_connection)

    def cleanup():
        get_logger().log_teardown_step(f"Deleting VM {vm_name}")
        KubectlDeleteVmKeywords(ssh_connection).delete_vm(vm_name, ignore_not_found=True)

        get_logger().log_teardown_step(f"Deleting helper pod {helper_pod_name}")
        KubectlFileDeleteKeywords(ssh_connection).delete_resources(
            f"{KUBEVIRT_VM_DIR}/affinity-s1-pod.yaml",
            ignore_not_found=True,
        )

        get_logger().log_teardown_step("Cleaning up remote VM directory")
        FileKeywords(ssh_connection).delete_directory(KUBEVIRT_VM_DIR)

        get_logger().log_teardown_step(f"Removing labels from node {target_node}")
        label_keywords.remove_label(target_node, "cpu")
        label_keywords.remove_label(target_node, "storage")

        get_logger().log_teardown_step("Cleaning up kubevirt environment")
        cleanup_kubevirt_environment(ssh_connection)

    request.addfinalizer(cleanup)

    get_logger().log_setup_step("Setting up kubevirt environment")
    setup_kubevirt_environment(ssh_connection)

    get_logger().log_setup_step("Creating registry secret for image pulls")
    setup_registry_secret(ssh_connection, request, vm_namespace)

    get_logger().log_test_case_step(f"Labelling node {target_node} with cpu=slow and storage=fast")
    label_keywords.label_node(target_node, "cpu", "slow")
    label_keywords.label_node(target_node, "storage", "fast")

    get_logger().log_test_case_step(f"Creating helper pod with security=S1 label on {target_node}")
    file_keywords = FileKeywords(ssh_connection)
    file_keywords.create_directory(KUBEVIRT_VM_DIR)
    helper_pod_yaml = "affinity-s1-pod.yaml.j2"
    YamlKeywords(ssh_connection).generate_yaml_file_from_template(
        get_stx_resource_path(f"resources/cloud_platform/containers/kubevirt/{helper_pod_yaml}"),
        {"target_node": target_node},
        "affinity-s1-pod.yaml",
        KUBEVIRT_VM_DIR,
    )
    KubectlFileApplyKeywords(ssh_connection).apply_resource_from_yaml(f"{KUBEVIRT_VM_DIR}/affinity-s1-pod.yaml")
    KubectlGetPodsKeywords(ssh_connection).wait_for_pods_to_reach_status(
        expected_status="Running",
        pod_names=[helper_pod_name],
        namespace=vm_namespace,
        timeout=60,
    )

    get_logger().log_test_case_step("Creating VM YAML with affinity rules")
    YamlKeywords(ssh_connection).generate_yaml_file_from_template(
        get_stx_resource_path(f"resources/cloud_platform/containers/kubevirt/{vm_yaml_template}"),
        {"vm_name": vm_name},
        "vm-cirros-affinity.yaml",
        KUBEVIRT_VM_DIR,
    )

    get_logger().log_test_case_step(f"Deploying VM {vm_name} with affinity rules")
    KubectlFileApplyKeywords(ssh_connection).apply_resource_from_yaml(remote_yaml_path)

    get_logger().log_test_case_step(f"Verifying VM {vm_name} is running on labelled node {target_node}")
    kubectl_vm = KubectlGetVmKeywords(ssh_connection)
    kubectl_vmi = KubectlGetVmiKeywords(ssh_connection)
    kubectl_vm.wait_for_vm_status(vm_name, "Running", timeout=120)
    kubectl_vmi.wait_for_vmi_status(vm_name, "Running", timeout=120)
    vm_host = kubectl_vmi.get_vmi_node(vm_name)
    validate_equals(vm_host, target_node, f"VM should be scheduled on labelled node {target_node}")

    get_logger().log_test_case_step(f"Logging into VM {vm_name} via virtctl console")
    VirtctlKeywords(ssh_connection).login_to_vm(vm_name, "cirros", "gocubsgo")


@mark.p2
def test_launch_vm_with_nodeselector(request: FixtureRequest):
    """
    Test launching a VM with nodeSelector constraining scheduling to a labelled node.

    Labels a worker node with app=kload, then deploys a VM with nodeSelector
    requiring that label and verifies the VM is scheduled on that node.

    Args:
        request (FixtureRequest): Pytest fixture request for teardown registration.

    Test Steps:
        - Cleanup kubevirt environment
        - Get a worker node to label
        - Setup kubevirt environment
        - Create registry secret for image pulls
        - Label worker node with app=kload
        - Deploy VM with nodeSelector app=kload
        - Verify VM is running on the labelled node
        - Login to VM via virtctl console
    """
    vm_name = "vm-nodeselector-kload"
    vm_yaml_template = "vm-nodeselector-kload.yaml.j2"
    remote_yaml_path = f"{KUBEVIRT_VM_DIR}/vm-nodeselector-kload.yaml"
    vm_namespace = "default"

    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()

    get_logger().log_setup_step("Cleanup kubevirt environment")
    cleanup_kubevirt_environment(ssh_connection)

    get_logger().log_setup_step("Getting a worker node to label")
    workers = SystemHostListKeywords(ssh_connection).get_workers()
    target_node = workers[0].get_host_name()
    get_logger().log_info(f"Target node for nodeSelector: {target_node}")

    label_keywords = KubectlLabelNodeKeywords(ssh_connection)

    def cleanup():
        get_logger().log_teardown_step(f"Deleting VM {vm_name}")
        KubectlDeleteVmKeywords(ssh_connection).delete_vm(vm_name, ignore_not_found=True)

        get_logger().log_teardown_step("Cleaning up remote VM directory")
        FileKeywords(ssh_connection).delete_directory(KUBEVIRT_VM_DIR)

        get_logger().log_teardown_step(f"Removing label app from node {target_node}")
        label_keywords.remove_label(target_node, "app")

        get_logger().log_teardown_step("Cleaning up kubevirt environment")
        cleanup_kubevirt_environment(ssh_connection)

    request.addfinalizer(cleanup)

    get_logger().log_setup_step("Setting up kubevirt environment")
    setup_kubevirt_environment(ssh_connection)

    get_logger().log_setup_step("Creating registry secret for image pulls")
    setup_registry_secret(ssh_connection, request, vm_namespace)

    get_logger().log_test_case_step(f"Labelling node {target_node} with app=kload")
    label_keywords.label_node(target_node, "app", "kload")

    get_logger().log_test_case_step("Creating VM YAML with nodeSelector app=kload")
    FileKeywords(ssh_connection).create_directory(KUBEVIRT_VM_DIR)
    YamlKeywords(ssh_connection).generate_yaml_file_from_template(
        get_stx_resource_path(f"resources/cloud_platform/containers/kubevirt/{vm_yaml_template}"),
        {"vm_name": vm_name},
        "vm-nodeselector-kload.yaml",
        KUBEVIRT_VM_DIR,
    )

    get_logger().log_test_case_step(f"Deploying VM {vm_name} with nodeSelector app=kload")
    KubectlFileApplyKeywords(ssh_connection).apply_resource_from_yaml(remote_yaml_path)

    get_logger().log_test_case_step(f"Verifying VM {vm_name} is running on {target_node}")
    kubectl_vm = KubectlGetVmKeywords(ssh_connection)
    kubectl_vmi = KubectlGetVmiKeywords(ssh_connection)
    kubectl_vm.wait_for_vm_status(vm_name, "Running", timeout=120)
    kubectl_vmi.wait_for_vmi_status(vm_name, "Running", timeout=120)
    vm_host = kubectl_vmi.get_vmi_node(vm_name)
    validate_equals(vm_host, target_node, f"VM should be scheduled on labelled node {target_node}")

    get_logger().log_test_case_step(f"Logging into VM {vm_name} via virtctl console")
    VirtctlKeywords(ssh_connection).wait_for_login_prompt(vm_name)
    VirtctlKeywords(ssh_connection).login_to_vm(vm_name, "cirros", "gocubsgo")


@mark.p2
def test_launch_vm_with_toleration(request: FixtureRequest):
    """
    Test that a VM with a toleration is scheduled on a tainted node.

    Applies a NoSchedule taint to a worker node and labels it with cpu=slow
    and storage=fast. Deploys a VM with a matching toleration and nodeSelector,
    then verifies it is scheduled on the tainted node.

    Args:
        request (FixtureRequest): Pytest fixture request for teardown registration.

    Test Steps:
        - Cleanup kubevirt environment
        - Get a worker node to taint and label
        - Setup kubevirt environment
        - Create registry secret for image pulls
        - Label worker node with cpu=slow and storage=fast
        - Taint worker node with key=value:NoSchedule
        - Deploy VM with matching toleration and nodeSelector
        - Verify VM is running on the tainted node
        - Login to VM via virtctl console
    """
    vm_name = "vm-toleration"
    vm_yaml_template = "vm-toleration.yaml.j2"
    remote_yaml_path = f"{KUBEVIRT_VM_DIR}/vm-toleration.yaml"
    vm_namespace = "default"
    taint_spec = "key=value:NoSchedule"

    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()

    get_logger().log_setup_step("Cleanup kubevirt environment")
    cleanup_kubevirt_environment(ssh_connection)

    get_logger().log_setup_step("Getting a worker node to taint and label")
    workers = SystemHostListKeywords(ssh_connection).get_workers()
    target_node = workers[0].get_host_name()
    get_logger().log_info(f"Target node for toleration test: {target_node}")

    label_keywords = KubectlLabelNodeKeywords(ssh_connection)
    taint_keywords = KubectlNodeTaintKeywords(ssh_connection)
    kubectl_vm = KubectlGetVmKeywords(ssh_connection)
    kubectl_vmi = KubectlGetVmiKeywords(ssh_connection)

    def cleanup():
        get_logger().log_teardown_step(f"Deleting VM {vm_name}")
        KubectlDeleteVmKeywords(ssh_connection).delete_vm(vm_name, ignore_not_found=True)

        get_logger().log_teardown_step("Cleaning up remote VM directory")
        FileKeywords(ssh_connection).delete_directory(KUBEVIRT_VM_DIR)

        get_logger().log_teardown_step(f"Removing taint from node {target_node}")
        taint_keywords.remove_taint(target_node, taint_spec)

        get_logger().log_teardown_step(f"Removing labels from node {target_node}")
        label_keywords.remove_label(target_node, "cpu")
        label_keywords.remove_label(target_node, "storage")

        get_logger().log_teardown_step("Cleaning up kubevirt environment")
        cleanup_kubevirt_environment(ssh_connection)

    request.addfinalizer(cleanup)

    get_logger().log_setup_step("Setting up kubevirt environment")
    setup_kubevirt_environment(ssh_connection)

    get_logger().log_setup_step("Creating registry secret for image pulls")
    setup_registry_secret(ssh_connection, request, vm_namespace)

    get_logger().log_test_case_step(f"Labelling node {target_node} with cpu=slow and storage=fast")
    label_keywords.label_node(target_node, "cpu", "slow")
    label_keywords.label_node(target_node, "storage", "fast")

    get_logger().log_test_case_step(f"Tainting node {target_node} with {taint_spec}")
    taint_keywords.add_taint(target_node, taint_spec)

    get_logger().log_test_case_step("Creating VM YAML with toleration")
    FileKeywords(ssh_connection).create_directory(KUBEVIRT_VM_DIR)
    YamlKeywords(ssh_connection).generate_yaml_file_from_template(
        get_stx_resource_path(f"resources/cloud_platform/containers/kubevirt/{vm_yaml_template}"),
        {"vm_name": vm_name},
        "vm-toleration.yaml",
        KUBEVIRT_VM_DIR,
    )

    get_logger().log_test_case_step(f"Deploying VM {vm_name} with toleration for {taint_spec}")
    KubectlFileApplyKeywords(ssh_connection).apply_resource_from_yaml(remote_yaml_path)

    get_logger().log_test_case_step(f"Verifying VM {vm_name} is running on tainted node {target_node}")
    kubectl_vm.wait_for_vm_status(vm_name, "Running", timeout=120)
    kubectl_vmi.wait_for_vmi_status(vm_name, "Running", timeout=120)
    vm_host = kubectl_vmi.get_vmi_node(vm_name)
    validate_equals(vm_host, target_node, f"VM should be scheduled on tainted node {target_node}")

    get_logger().log_test_case_step(f"Logging into VM {vm_name} via virtctl console")
    VirtctlKeywords(ssh_connection).login_to_vm(vm_name, "cirros", "gocubsgo")


@mark.p1
def test_launch_vm_with_two_cpu(request: FixtureRequest):
    """
    Test launching a VM with 2 dedicated CPUs using KubeVirt.

    Enables the CPUManager feature gate via a helm override on install, ensures at least
    one node has cpumanager=true, then deploys a VM with dedicatedCpuPlacement.
    Verifies the VM reaches Running state, checks CPU count via lscpu inside
    the VM, and verifies dedicated CPU pinning on the host.

    Args:
        request (FixtureRequest): Pytest fixture request for teardown registration.

    Test Steps:
        - Cleanup and setup kubevirt environment with CPUManager feature gate
        - Create registry secret for image pulls
        - Verify cpumanager=true label on at least one node
        - Deploy VM with 2 dedicated CPUs
        - Verify VM reaches Running state
        - Verify VMI is ready with IP assignment
        - Wait for the guest OS to reach the console login prompt
        - Verify CPU count via lscpu inside the VM
        - Verify dedicated CPU pinning on the host
    """
    vm_name = "vm-cirros-2cpus"
    vm_yaml_resource = "resources/cloud_platform/containers/kubevirt/cirros-vm-containerdisk-2-cores.yaml"
    remote_yaml_path = f"{KUBEVIRT_VM_DIR}/cirros-vm-containerdisk-2-cores.yaml"
    vm_namespace = "default"

    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()

    get_logger().log_setup_step("Cleanup kubevirt environment")
    cleanup_kubevirt_environment(ssh_connection)

    def cleanup():
        get_logger().log_teardown_step(f"Deleting VM {vm_name}")
        KubectlDeleteVmKeywords(ssh_connection).delete_vm(vm_name, ignore_not_found=True)

        get_logger().log_teardown_step("Cleaning up remote VM directory")
        FileKeywords(ssh_connection).delete_directory(KUBEVIRT_VM_DIR)

        get_logger().log_teardown_step("Cleaning up kubevirt environment")
        cleanup_kubevirt_environment(ssh_connection)

    request.addfinalizer(cleanup)

    get_logger().log_setup_step("Setting up kubevirt environment with CPUManager feature gate")
    setup_kubevirt_environment(ssh_connection, feature_gates=CPU_MANAGER_FEATURE_GATES)

    get_logger().log_setup_step("Creating registry secret for image pulls")
    setup_registry_secret(ssh_connection, request, vm_namespace)

    get_logger().log_test_case_step("Verifying cpumanager=true label on at least one node")
    ensure_cpumanager_enabled(ssh_connection)

    get_logger().log_test_case_step("Uploading VM YAML to remote host")
    file_keywords = FileKeywords(ssh_connection)
    file_keywords.create_directory(KUBEVIRT_VM_DIR)
    file_keywords.upload_file(get_stx_resource_path(vm_yaml_resource), remote_yaml_path)

    get_logger().log_test_case_step(f"Deploying VM {vm_name} with 2 dedicated CPUs")
    KubectlFileApplyKeywords(ssh_connection).apply_resource_from_yaml(remote_yaml_path)

    get_logger().log_test_case_step(f"Verifying VM {vm_name} reaches Running state")
    kubectl_vm = KubectlGetVmKeywords(ssh_connection)
    kubectl_vmi = KubectlGetVmiKeywords(ssh_connection)
    kubectl_vm.wait_for_vm_status(vm_name, "Running", timeout=120)
    kubectl_vmi.wait_for_vmi_status(vm_name, "Running", timeout=120)

    get_logger().log_test_case_step(f"Verifying VMI {vm_name} is ready with IP assignment")
    kubectl_vmi.wait_for_vmi_ready(vm_name, timeout=60)

    get_logger().log_test_case_step(f"Waiting for VM {vm_name} guest OS to reach the login prompt")
    VirtctlKeywords(ssh_connection).wait_for_login_prompt(vm_name)

    get_logger().log_test_case_step(f"Verifying VM {vm_name} has 2 CPUs via console")
    VirtctlKeywords(ssh_connection).check_vm_cpu_count(vm_name, expected_cpus=2)

    get_logger().log_test_case_step(f"Verifying VM {vm_name} is using dedicated CPU placement")
    verify_vm_dedicated_cpus(ssh_connection, vm_name, expected_cpu_count=2)


@mark.p3
def test_launch_vm_with_dedicated_cpu(request: FixtureRequest):
    """
    Test launching a VM with 6 dedicated CPUs using KubeVirt.

    Covers the additional 6-core scenario from CGTS-55134: when 'cores' is set
    under the CPU spec together with dedicatedCpuPlacement, the system assigns
    that many dedicated CPUs from the shared (application) pool on the WRCP host.

    Enables the CPUManager feature gate via a helm override on install, ensures at least
    one node has cpumanager=true, then deploys a VM with dedicatedCpuPlacement
    and cores: 6. Verifies the VM reaches Running state, checks CPU count via
    lscpu inside the VM, and verifies dedicated CPU pinning on the host.

    Args:
        request (FixtureRequest): Pytest fixture request for teardown registration.

    Test Steps:
        - Cleanup and setup kubevirt environment with CPUManager feature gate
        - Create registry secret for image pulls
        - Verify cpumanager=true label on at least one node
        - Deploy VM with 6 dedicated CPUs
        - Verify VM reaches Running state
        - Verify VMI is ready with IP assignment
        - Wait for the guest OS to reach the console login prompt
        - Verify CPU count via lscpu inside the VM
        - Verify dedicated CPU pinning on the host
    """
    vm_name = "vm-cirros-6cpus"
    vm_yaml_resource = "resources/cloud_platform/containers/kubevirt/cirros-vm-containerdisk-6-cores.yaml"
    remote_yaml_path = f"{KUBEVIRT_VM_DIR}/cirros-vm-containerdisk-6-cores.yaml"
    vm_namespace = "default"

    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()

    get_logger().log_setup_step("Cleanup kubevirt environment")
    cleanup_kubevirt_environment(ssh_connection)

    def cleanup():
        get_logger().log_teardown_step(f"Deleting VM {vm_name}")
        KubectlDeleteVmKeywords(ssh_connection).delete_vm(vm_name, ignore_not_found=True)

        get_logger().log_teardown_step("Cleaning up remote VM directory")
        FileKeywords(ssh_connection).delete_directory(KUBEVIRT_VM_DIR)

        get_logger().log_teardown_step("Cleaning up kubevirt environment")
        cleanup_kubevirt_environment(ssh_connection)

    request.addfinalizer(cleanup)

    get_logger().log_setup_step("Setting up kubevirt environment with CPUManager feature gate")
    setup_kubevirt_environment(ssh_connection, feature_gates=CPU_MANAGER_FEATURE_GATES)

    get_logger().log_setup_step("Creating registry secret for image pulls")
    setup_registry_secret(ssh_connection, request, vm_namespace)

    get_logger().log_test_case_step("Verifying cpumanager=true label on at least one node")
    ensure_cpumanager_enabled(ssh_connection)

    get_logger().log_test_case_step("Uploading VM YAML to remote host")
    file_keywords = FileKeywords(ssh_connection)
    file_keywords.create_directory(KUBEVIRT_VM_DIR)
    file_keywords.upload_file(get_stx_resource_path(vm_yaml_resource), remote_yaml_path)

    get_logger().log_test_case_step(f"Deploying VM {vm_name} with 6 dedicated CPUs")
    KubectlFileApplyKeywords(ssh_connection).apply_resource_from_yaml(remote_yaml_path)

    get_logger().log_test_case_step(f"Verifying VM {vm_name} reaches Running state")
    kubectl_vm = KubectlGetVmKeywords(ssh_connection)
    kubectl_vmi = KubectlGetVmiKeywords(ssh_connection)
    kubectl_vm.wait_for_vm_status(vm_name, "Running", timeout=120)
    kubectl_vmi.wait_for_vmi_status(vm_name, "Running", timeout=120)

    get_logger().log_test_case_step(f"Verifying VMI {vm_name} is ready with IP assignment")
    kubectl_vmi.wait_for_vmi_ready(vm_name, timeout=60)

    get_logger().log_test_case_step(f"Waiting for VM {vm_name} guest OS to reach the login prompt")
    VirtctlKeywords(ssh_connection).wait_for_login_prompt(vm_name)

    get_logger().log_test_case_step(f"Verifying VM {vm_name} has 6 CPUs via console")
    VirtctlKeywords(ssh_connection).check_vm_cpu_count(vm_name, expected_cpus=6)

    get_logger().log_test_case_step(f"Verifying VM {vm_name} is using dedicated CPU placement")
    verify_vm_dedicated_cpus(ssh_connection, vm_name, expected_cpu_count=6)


@mark.p3
def test_launch_debian11_vm_with_cdi_upload(request: FixtureRequest):
    """
    Test launching Debian VM with CDI image upload.

    This test validates the complete workflow of deploying a Debian virtual machine
    using KubeVirt with CDI (Containerized Data Importer) for image management. It
    downloads a Debian 11 bullseye QCOW2 cloud image, uploads it to persistent
    storage via virtctl image-upload, and launches a VM with cloud-init.

    Args:
        request (FixtureRequest): Pytest fixture request for teardown registration.

    Test Steps:
        - Setup kubevirt environment
        - Copy VM yaml file to controller
        - Download Debian 11 bullseye QCOW2 image
        - Upload image to CDI using virtctl image-upload
        - Apply VM manifest with cloud-init configuration
        - Verify VM reaches Running state within 180 seconds
        - Verify VMI is ready with IP assignment
        - Cleanup: Delete VM, DataVolume, and remove image file
    """
    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()
    vm_name = "debian1180"
    pvc_name = "debian1180qcow"
    pvc_size = "5Gi"
    image_name = "debian-11-generic"
    vm_manifest = "vm-debian.yaml"
    remote_yaml_path = f"{KUBEVIRT_VM_DIR}/{vm_manifest}"

    kubevirt_images = ImageManifestKeywords(
        ssh_connection,
        get_stx_resource_path("resources/cloud_platform/containers/kubevirt/kubevirt_images.json5"),
    )
    image_filename = kubevirt_images.get_image_filename(image_name)
    local_image_path = f"{KUBEVIRT_VM_DIR}/{image_filename}"

    get_logger().log_setup_step("Cleanup and then Setup kubevirt environment")
    cleanup_kubevirt_environment(ssh_connection)

    def cleanup() -> None:
        """Clean up VM, DataVolume, image file, and kubevirt environment."""
        get_logger().log_teardown_step(f"Delete VM {vm_name}")
        KubectlDeleteVmKeywords(ssh_connection).delete_vm(vm_name, ignore_not_found=True)
        get_logger().log_teardown_step(f"Delete DataVolume {pvc_name}")
        KubectlDatavolumeKeywords(ssh_connection).delete_datavolume(pvc_name)
        get_logger().log_teardown_step("Cleaning up image file")
        FileKeywords(ssh_connection).delete_file(local_image_path)
        get_logger().log_teardown_step("Removing kubevirt application if not already removed")
        cleanup_kubevirt_environment(ssh_connection)

    request.addfinalizer(cleanup)

    get_logger().log_setup_step("Setting up kubevirt environment")
    setup_kubevirt_environment(ssh_connection)

    # The CDI upload pod runs in the VM namespace and pulls cdi-uploadserver from
    # registry.local with the default-registry-key secret, so it needs the
    # platform credential (see setup_platform_registry_secret).
    get_logger().log_setup_step("Copying platform registry secret for image pulls")
    setup_platform_registry_secret(ssh_connection, request)

    get_logger().log_test_case_step("Copy VM yaml file to controller")
    FileKeywords(ssh_connection).create_directory(KUBEVIRT_VM_DIR)
    FileKeywords(ssh_connection).upload_file(
        get_stx_resource_path(f"resources/cloud_platform/containers/kubevirt/{vm_manifest}"),
        remote_yaml_path,
    )

    get_logger().log_test_case_step("Download Debian bullseye QCOW2 image")
    kubevirt_images.download_image(image_name, KUBEVIRT_VM_DIR)

    get_logger().log_test_case_step("Create DataVolume and wait for upload ready")
    dv_yaml_path = YamlKeywords(ssh_connection).generate_yaml_file_from_template(
        get_stx_resource_path("resources/cloud_platform/containers/kubevirt/datavolume-template.yaml.j2"),
        {"dv_name": pvc_name, "size": pvc_size, "access_mode": "ReadWriteOnce", "storage_class": None},
        f"dv-{pvc_name}.yaml",
        KUBEVIRT_VM_DIR,
    )
    KubectlDatavolumeKeywords(ssh_connection).create_datavolume(dv_yaml_path, pvc_name, timeout=300)

    get_logger().log_test_case_step("Upload image to CDI using virtctl")
    endpoint = KubectlGetServiceKeywords(ssh_connection).get_service_endpoint("cdi-uploadproxy", namespace="cdi")
    uploadproxy_url = f"https://{endpoint}"
    VirtctlKeywords(ssh_connection).image_upload(
        image_path=local_image_path,
        pvc_name=pvc_name,
        pvc_size=pvc_size,
        uploadproxy_url=uploadproxy_url,
        insecure=True,
        access_mode="ReadWriteOnce",
        no_create=True,
    )

    get_logger().log_test_case_step(f"Deploy VM {vm_name}")
    kubectl_apply = KubectlFileApplyKeywords(ssh_connection)
    kubectl_apply.apply_resource_from_yaml(remote_yaml_path)

    get_logger().log_test_case_step(f"Verify the status of VM {vm_name}")
    kubectl_vm = KubectlGetVmKeywords(ssh_connection)
    kubectl_vm.wait_for_vm_status(vm_name, "Running", timeout=180)

    get_logger().log_test_case_step(f"Verify the IP and controller of VM {vm_name}")
    kubectl_vmi = KubectlGetVmiKeywords(ssh_connection)
    kubectl_vmi.wait_for_vmi_ready(vm_name, timeout=60)

    get_logger().log_test_case_step(f"Login to VM {vm_name} via virtctl console")
    VirtctlKeywords(ssh_connection).login_to_vm(vm_name, "debian", "password")


@mark.p3
def test_launch_debian12_vm_with_cdi_upload(request: FixtureRequest):
    """
    Test launching Debian 12 VM with CDI image upload.

    This test validates the complete workflow of deploying a Debian 12 (bookworm)
    virtual machine using KubeVirt with CDI (Containerized Data Importer) for
    image management. It downloads a Debian 12 bookworm QCOW2 cloud image,
    uploads it to persistent storage via virtctl image-upload, and launches
    a VM with cloud-init.

    Args:
        request (FixtureRequest): Pytest fixture request for teardown registration.

    Test Steps:
        - Setup kubevirt environment
        - Copy VM yaml file to controller
        - Download Debian 12 bookworm QCOW2 image
        - Upload image to CDI using virtctl image-upload
        - Apply VM manifest with cloud-init configuration
        - Verify VM reaches Running state within 180 seconds
        - Verify VMI is ready with IP assignment
        - Login to VM via virtctl console
        - Cleanup: Delete VM, DataVolume, and remove image file
    """
    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()
    vm_name = "debian1280"
    pvc_name = "debian1280qcow"
    pvc_size = "5Gi"
    image_name = "debian-12-generic"
    vm_manifest = "vm-debian12.yaml"
    remote_yaml_path = f"{KUBEVIRT_VM_DIR}/{vm_manifest}"

    kubevirt_images = ImageManifestKeywords(
        ssh_connection,
        get_stx_resource_path("resources/cloud_platform/containers/kubevirt/kubevirt_images.json5"),
    )
    image_filename = kubevirt_images.get_image_filename(image_name)
    local_image_path = f"{KUBEVIRT_VM_DIR}/{image_filename}"

    get_logger().log_setup_step("Cleanup and then Setup kubevirt environment")
    cleanup_kubevirt_environment(ssh_connection)

    def cleanup() -> None:
        """Clean up VM, DataVolume, image file, and kubevirt environment."""
        get_logger().log_teardown_step(f"Delete VM {vm_name}")
        KubectlDeleteVmKeywords(ssh_connection).delete_vm(vm_name, ignore_not_found=True)
        get_logger().log_teardown_step(f"Delete DataVolume {pvc_name}")
        KubectlDatavolumeKeywords(ssh_connection).delete_datavolume(pvc_name)
        get_logger().log_teardown_step("Cleaning up image file")
        FileKeywords(ssh_connection).delete_file(local_image_path)
        get_logger().log_teardown_step("Removing kubevirt application if not already removed")
        cleanup_kubevirt_environment(ssh_connection)

    request.addfinalizer(cleanup)

    get_logger().log_setup_step("Setting up kubevirt environment")
    setup_kubevirt_environment(ssh_connection)

    # The CDI upload pod runs in the VM namespace and pulls cdi-uploadserver from
    # registry.local with the default-registry-key secret, so it needs the
    # platform credential (see setup_platform_registry_secret).
    get_logger().log_setup_step("Copying platform registry secret for image pulls")
    setup_platform_registry_secret(ssh_connection, request)

    get_logger().log_test_case_step("Copy VM yaml file to controller")
    FileKeywords(ssh_connection).create_directory(KUBEVIRT_VM_DIR)
    FileKeywords(ssh_connection).upload_file(
        get_stx_resource_path(f"resources/cloud_platform/containers/kubevirt/{vm_manifest}"),
        remote_yaml_path,
    )

    get_logger().log_test_case_step("Download Debian 12 bookworm QCOW2 image")
    kubevirt_images.download_image(image_name, KUBEVIRT_VM_DIR)

    get_logger().log_test_case_step("Create DataVolume and wait for upload ready")
    dv_yaml_path = YamlKeywords(ssh_connection).generate_yaml_file_from_template(
        get_stx_resource_path("resources/cloud_platform/containers/kubevirt/datavolume-template.yaml.j2"),
        {"dv_name": pvc_name, "size": pvc_size, "access_mode": "ReadWriteOnce", "storage_class": None},
        f"dv-{pvc_name}.yaml",
        KUBEVIRT_VM_DIR,
    )
    KubectlDatavolumeKeywords(ssh_connection).create_datavolume(dv_yaml_path, pvc_name, timeout=300)

    get_logger().log_test_case_step("Upload image to CDI using virtctl")
    endpoint = KubectlGetServiceKeywords(ssh_connection).get_service_endpoint("cdi-uploadproxy", namespace="cdi")
    uploadproxy_url = f"https://{endpoint}"
    VirtctlKeywords(ssh_connection).image_upload(
        image_path=local_image_path,
        pvc_name=pvc_name,
        pvc_size=pvc_size,
        uploadproxy_url=uploadproxy_url,
        insecure=True,
        access_mode="ReadWriteOnce",
        no_create=True,
    )

    get_logger().log_test_case_step(f"Deploy VM {vm_name}")
    kubectl_apply = KubectlFileApplyKeywords(ssh_connection)
    kubectl_apply.apply_resource_from_yaml(remote_yaml_path)

    get_logger().log_test_case_step(f"Verify the status of VM {vm_name}")
    kubectl_vm = KubectlGetVmKeywords(ssh_connection)
    kubectl_vm.wait_for_vm_status(vm_name, "Running", timeout=180)

    get_logger().log_test_case_step(f"Verify the IP and controller of VM {vm_name}")
    kubectl_vmi = KubectlGetVmiKeywords(ssh_connection)
    kubectl_vmi.wait_for_vmi_ready(vm_name, timeout=60)

    get_logger().log_test_case_step(f"Login to VM {vm_name} via virtctl console")
    VirtctlKeywords(ssh_connection).login_to_vm(vm_name, "debian", "password")


@mark.p3
def test_launch_ubuntu_lunar_vm_with_cdi_upload(request: FixtureRequest) -> None:
    """Test launching Ubuntu 23.04 Lunar VM with CDI image upload.

    This test validates the complete workflow of deploying an Ubuntu 23.04 (Lunar)
    virtual machine using KubeVirt with CDI (Containerized Data Importer) for
    image management. It downloads an Ubuntu 23.04 Lunar cloud image, uploads it
    to persistent storage via virtctl image-upload, and launches a VM with cloud-init.

    Args:
        request (FixtureRequest): Pytest fixture request for teardown registration.

    Test Steps:
        - Setup kubevirt environment
        - Copy VM yaml file to controller
        - Download Ubuntu 23.04 Lunar cloud image
        - Create DataVolume and wait for upload ready
        - Upload image to CDI using virtctl image-upload
        - Apply VM manifest with cloud-init configuration
        - Verify VM reaches Running state within 180 seconds
        - Verify VMI is ready with IP assignment
        - Login to VM via virtctl console
        - Cleanup: Delete VM, DataVolume, and remove image file
    """
    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()
    vm_name = "ubuntu2304"
    pvc_name = "ubuntu2304img"
    pvc_size = "5Gi"
    image_name = "ubuntu-23.04-lunar"
    vm_manifest = "vm-ubuntu.yaml"
    remote_yaml_path = f"{KUBEVIRT_VM_DIR}/{vm_manifest}"

    kubevirt_images = ImageManifestKeywords(
        ssh_connection,
        get_stx_resource_path("resources/cloud_platform/containers/kubevirt/kubevirt_images.json5"),
    )
    image_filename = kubevirt_images.get_image_filename(image_name)
    local_image_path = f"{KUBEVIRT_VM_DIR}/{image_filename}"

    get_logger().log_setup_step("Cleanup and then Setup kubevirt environment")
    cleanup_kubevirt_environment(ssh_connection)

    def cleanup() -> None:
        """Clean up VM, DataVolume, image file, and kubevirt environment."""
        get_logger().log_teardown_step(f"Delete VM {vm_name}")
        KubectlDeleteVmKeywords(ssh_connection).delete_vm(vm_name, ignore_not_found=True)
        get_logger().log_teardown_step(f"Delete DataVolume {pvc_name}")
        KubectlDatavolumeKeywords(ssh_connection).delete_datavolume(pvc_name)
        get_logger().log_teardown_step("Cleaning up image file")
        FileKeywords(ssh_connection).delete_file(local_image_path)
        get_logger().log_teardown_step("Removing kubevirt application if not already removed")
        cleanup_kubevirt_environment(ssh_connection)

    request.addfinalizer(cleanup)

    get_logger().log_setup_step("Setting up kubevirt environment")
    setup_kubevirt_environment(ssh_connection)

    # The CDI upload pod runs in the VM namespace and pulls cdi-uploadserver from
    # registry.local with the default-registry-key secret, so it needs the
    # platform credential (see setup_platform_registry_secret).
    get_logger().log_setup_step("Copying platform registry secret for image pulls")
    setup_platform_registry_secret(ssh_connection, request)

    get_logger().log_test_case_step("Copy VM yaml file to controller")
    FileKeywords(ssh_connection).create_directory(KUBEVIRT_VM_DIR)
    FileKeywords(ssh_connection).upload_file(
        get_stx_resource_path(f"resources/cloud_platform/containers/kubevirt/{vm_manifest}"),
        remote_yaml_path,
    )

    get_logger().log_test_case_step("Download Ubuntu 23.04 Lunar cloud image")
    kubevirt_images.download_image(image_name, KUBEVIRT_VM_DIR)

    get_logger().log_test_case_step("Create DataVolume and wait for upload ready")
    dv_yaml_path = YamlKeywords(ssh_connection).generate_yaml_file_from_template(
        get_stx_resource_path("resources/cloud_platform/containers/kubevirt/datavolume-template.yaml.j2"),
        {"dv_name": pvc_name, "size": pvc_size, "access_mode": "ReadWriteOnce", "storage_class": None},
        f"dv-{pvc_name}.yaml",
        KUBEVIRT_VM_DIR,
    )
    KubectlDatavolumeKeywords(ssh_connection).create_datavolume(dv_yaml_path, pvc_name, timeout=300)

    get_logger().log_test_case_step("Upload image to CDI using virtctl")
    endpoint = KubectlGetServiceKeywords(ssh_connection).get_service_endpoint("cdi-uploadproxy", namespace="cdi")
    uploadproxy_url = f"https://{endpoint}"
    VirtctlKeywords(ssh_connection).image_upload(
        image_path=local_image_path,
        pvc_name=pvc_name,
        pvc_size=pvc_size,
        uploadproxy_url=uploadproxy_url,
        insecure=True,
        access_mode="ReadWriteOnce",
        no_create=True,
    )

    get_logger().log_test_case_step(f"Deploy VM {vm_name}")
    kubectl_apply = KubectlFileApplyKeywords(ssh_connection)
    kubectl_apply.apply_resource_from_yaml(remote_yaml_path)

    get_logger().log_test_case_step(f"Verify the status of VM {vm_name}")
    kubectl_vm = KubectlGetVmKeywords(ssh_connection)
    kubectl_vm.wait_for_vm_status(vm_name, "Running", timeout=180)

    get_logger().log_test_case_step(f"Verify the IP and controller of VM {vm_name}")
    kubectl_vmi = KubectlGetVmiKeywords(ssh_connection)
    kubectl_vmi.wait_for_vmi_ready(vm_name, timeout=60)

    get_logger().log_test_case_step(f"Login to VM {vm_name} via virtctl console")
    VirtctlKeywords(ssh_connection).login_to_vm(vm_name, "ubuntu", "password")


@mark.p2
def test_launch_vm_with_configured_memory_512m(request: FixtureRequest) -> None:
    """
    Test launching Cirros VM with configured memory using containerDisk.

    This test validates deploying a virtual machine with specific memory configuration
    using KubeVirt with containerDisk image. It demonstrates launching a Cirros VM with
    512MB of memory using a pre-built container disk image, then verifies the VM is
    running and the memory allocation is correct.

    Args:
        request (FixtureRequest): Pytest fixture request for teardown registration.

    Test Steps:
        - Cleanup and then Setup kubevirt environment
        - Setting up kubevirt environment
        - Setting up registry secret for image pulls in default namespace
        - Copy VM yaml file to controller
        - Deploy VM with 512MB memory
        - Verify the status of VM
        - Verify the IP and controller of VM
        - Login to VM via virtctl console
        - Verify memory allocation on VM
        - Cleanup: Delete VM and remove kubevirt application
    """
    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()
    vm_name = "vm-cirros-512mi"
    vm_manifest = "cirros-vm-512mi.yaml"
    remote_yaml_path = f"{KUBEVIRT_VM_DIR}/{vm_manifest}"
    vm_template = "cirros-vm-memory.yaml.j2"

    get_logger().log_setup_step("Cleanup and then Setup kubevirt environment")
    cleanup_kubevirt_environment(ssh_connection)

    def cleanup() -> None:
        """Clean up VM and kubevirt environment."""
        get_logger().log_teardown_step(f"Delete VM {vm_name}")
        KubectlDeleteVmKeywords(ssh_connection).delete_vm(vm_name, ignore_not_found=True)
        get_logger().log_teardown_step("Removing kubevirt application if not already removed")
        cleanup_kubevirt_environment(ssh_connection)

    request.addfinalizer(cleanup)

    get_logger().log_setup_step("Setting up kubevirt environment")
    setup_kubevirt_environment(ssh_connection)

    get_logger().log_setup_step("Setting up registry secret for image pulls in default namespace")
    setup_registry_secret(ssh_connection, request, namespace="default")

    get_logger().log_test_case_step("Copy VM yaml file to controller")
    FileKeywords(ssh_connection).create_directory(KUBEVIRT_VM_DIR)
    YamlKeywords(ssh_connection).generate_yaml_file_from_template(
        get_stx_resource_path(f"resources/cloud_platform/containers/kubevirt/{vm_template}"),
        {"vm_name": vm_name, "memory": "512Mi"},
        vm_manifest,
        KUBEVIRT_VM_DIR,
    )

    get_logger().log_test_case_step(f"Deploy VM {vm_name}")
    kubectl_apply = KubectlFileApplyKeywords(ssh_connection)
    kubectl_apply.apply_resource_from_yaml(remote_yaml_path)

    get_logger().log_test_case_step(f"Verify the status of VM {vm_name}")
    kubectl_vm = KubectlGetVmKeywords(ssh_connection)
    kubectl_vm.wait_for_vm_status(vm_name, "Running", timeout=180)

    get_logger().log_test_case_step(f"Verify the IP and controller of VM {vm_name}")
    kubectl_vmi = KubectlGetVmiKeywords(ssh_connection)
    kubectl_vmi.wait_for_vmi_ready(vm_name, timeout=60)

    get_logger().log_test_case_step(f"Waiting for VM {vm_name} guest OS to reach the login prompt")
    VirtctlKeywords(ssh_connection).wait_for_login_prompt(vm_name)

    get_logger().log_test_case_step(f"Verify memory allocation on VM {vm_name}")
    VirtctlKeywords(ssh_connection).check_vm_memory(vm_name, expected_memory_mb=512)


@mark.p3
def test_launch_vm_with_configured_memory_1gi(request: FixtureRequest):
    """
    Test launching Cirros VM with 1Gi memory using containerDisk.

    This test validates deploying a virtual machine with 1Gi memory configuration
    using KubeVirt with containerDisk image. It demonstrates launching a Cirros VM
    with 1GB of memory using a pre-built container disk image, then verifies the VM
    is running and the memory allocation is correct.

    Args:
        request (FixtureRequest): Pytest fixture request for teardown registration.

    Test Steps:
        - Cleanup and then setup kubevirt environment
        - Setting up kubevirt environment
        - Setting up registry secret for image pulls in default namespace
        - Copy VM yaml file to controller
        - Deploy VM with 1Gi memory
        - Verify the status of VM
        - Verify the IP and controller of VM
        - Verify memory allocation on VM
        - Cleanup: Delete VM and remove kubevirt application
    """
    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()
    vm_name = "vm-cirros-1gi"
    vm_manifest = "cirros-vm-1gi.yaml"
    remote_yaml_path = f"{KUBEVIRT_VM_DIR}/{vm_manifest}"
    vm_template = "cirros-vm-memory.yaml.j2"

    get_logger().log_setup_step("Cleanup and then setup kubevirt environment")
    cleanup_kubevirt_environment(ssh_connection)

    def cleanup() -> None:
        """Clean up VM and kubevirt environment."""
        get_logger().log_teardown_step(f"Delete VM {vm_name}")
        KubectlDeleteVmKeywords(ssh_connection).delete_vm(vm_name, ignore_not_found=True)
        get_logger().log_teardown_step("Removing kubevirt application if not already removed")
        cleanup_kubevirt_environment(ssh_connection)

    request.addfinalizer(cleanup)

    get_logger().log_setup_step("Setting up kubevirt environment")
    setup_kubevirt_environment(ssh_connection)

    get_logger().log_setup_step("Setting up registry secret for image pulls in default namespace")
    setup_registry_secret(ssh_connection, request, namespace="default")

    get_logger().log_test_case_step("Copy VM yaml file to controller")
    FileKeywords(ssh_connection).create_directory(KUBEVIRT_VM_DIR)
    YamlKeywords(ssh_connection).generate_yaml_file_from_template(
        get_stx_resource_path(f"resources/cloud_platform/containers/kubevirt/{vm_template}"),
        {"vm_name": vm_name, "memory": "1Gi"},
        vm_manifest,
        KUBEVIRT_VM_DIR,
    )

    get_logger().log_test_case_step(f"Deploy VM {vm_name} with 1Gi memory")
    KubectlFileApplyKeywords(ssh_connection).apply_resource_from_yaml(remote_yaml_path)

    get_logger().log_test_case_step(f"Verify the status of VM {vm_name}")
    kubectl_vm = KubectlGetVmKeywords(ssh_connection)
    kubectl_vm.wait_for_vm_status(vm_name, "Running", timeout=180)

    get_logger().log_test_case_step(f"Verify the IP and controller of VM {vm_name}")
    kubectl_vmi = KubectlGetVmiKeywords(ssh_connection)
    kubectl_vmi.wait_for_vmi_ready(vm_name, timeout=60)

    get_logger().log_test_case_step(f"Waiting for VM {vm_name} guest OS to reach the login prompt")
    VirtctlKeywords(ssh_connection).wait_for_login_prompt(vm_name)

    get_logger().log_test_case_step(f"Verify memory allocation on VM {vm_name}")
    VirtctlKeywords(ssh_connection).check_vm_memory(vm_name, expected_memory_mb=1024)


@mark.p3
def test_launch_vm_with_configured_memory_8gi(request: FixtureRequest):
    """
    Test launching Cirros VM with 8Gi memory using containerDisk.

    This test validates deploying a virtual machine with 8Gi memory configuration
    using KubeVirt with containerDisk image. It demonstrates launching a Cirros VM
    with 8GB of memory using a pre-built container disk image, then verifies the VM
    is running and the memory allocation is correct.

    Args:
        request (FixtureRequest): Pytest fixture request for teardown registration.

    Test Steps:
        - Cleanup and then setup kubevirt environment
        - Setting up kubevirt environment
        - Setting up registry secret for image pulls in default namespace
        - Copy VM yaml file to controller
        - Deploy VM with 8Gi memory
        - Verify the status of VM
        - Verify the IP and controller of VM
        - Verify memory allocation on VM
        - Cleanup: Delete VM and remove kubevirt application
    """
    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()
    vm_name = "vm-cirros-8gi"
    vm_manifest = "cirros-vm-8gi.yaml"
    remote_yaml_path = f"{KUBEVIRT_VM_DIR}/{vm_manifest}"
    vm_template = "cirros-vm-memory.yaml.j2"

    get_logger().log_setup_step("Cleanup and then setup kubevirt environment")
    cleanup_kubevirt_environment(ssh_connection)

    def cleanup() -> None:
        """Clean up VM and kubevirt environment."""
        get_logger().log_teardown_step(f"Delete VM {vm_name}")
        KubectlDeleteVmKeywords(ssh_connection).delete_vm(vm_name, ignore_not_found=True)
        get_logger().log_teardown_step("Removing kubevirt application if not already removed")
        cleanup_kubevirt_environment(ssh_connection)

    request.addfinalizer(cleanup)

    get_logger().log_setup_step("Setting up kubevirt environment")
    setup_kubevirt_environment(ssh_connection)

    get_logger().log_setup_step("Setting up registry secret for image pulls in default namespace")
    setup_registry_secret(ssh_connection, request, namespace="default")

    get_logger().log_test_case_step("Copy VM yaml file to controller")
    FileKeywords(ssh_connection).create_directory(KUBEVIRT_VM_DIR)
    YamlKeywords(ssh_connection).generate_yaml_file_from_template(
        get_stx_resource_path(f"resources/cloud_platform/containers/kubevirt/{vm_template}"),
        {"vm_name": vm_name, "memory": "8Gi"},
        vm_manifest,
        KUBEVIRT_VM_DIR,
    )

    get_logger().log_test_case_step(f"Deploy VM {vm_name} with 8Gi memory")
    KubectlFileApplyKeywords(ssh_connection).apply_resource_from_yaml(remote_yaml_path)

    get_logger().log_test_case_step(f"Verify the status of VM {vm_name}")
    kubectl_vm = KubectlGetVmKeywords(ssh_connection)
    kubectl_vm.wait_for_vm_status(vm_name, "Running", timeout=180)

    get_logger().log_test_case_step(f"Verify the IP and controller of VM {vm_name}")
    kubectl_vmi = KubectlGetVmiKeywords(ssh_connection)
    kubectl_vmi.wait_for_vmi_ready(vm_name, timeout=60)

    get_logger().log_test_case_step(f"Waiting for VM {vm_name} guest OS to reach the login prompt")
    VirtctlKeywords(ssh_connection).wait_for_login_prompt(vm_name)

    get_logger().log_test_case_step(f"Verify memory allocation on VM {vm_name}")
    VirtctlKeywords(ssh_connection).check_vm_memory(vm_name, expected_memory_mb=8192)


@mark.p3
def test_launch_vm_with_configured_memory_16gi(request: FixtureRequest):
    """
    Test launching Cirros VM with 16Gi memory using containerDisk.

    This test validates deploying a virtual machine with 16Gi memory configuration
    using KubeVirt with containerDisk image. It demonstrates launching a Cirros VM
    with 16GB of memory using a pre-built container disk image, then verifies the VM
    is running and the memory allocation is correct.

    Args:
        request (FixtureRequest): Pytest fixture request for teardown registration.

    Test Steps:
        - Cleanup and then setup kubevirt environment
        - Setting up kubevirt environment
        - Setting up registry secret for image pulls in default namespace
        - Copy VM yaml file to controller
        - Deploy VM with 16Gi memory
        - Verify the status of VM
        - Verify the IP and controller of VM
        - Verify memory allocation on VM
        - Cleanup: Delete VM and remove kubevirt application
    """
    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()
    vm_name = "vm-cirros-16gi"
    vm_manifest = "cirros-vm-16gi.yaml"
    remote_yaml_path = f"{KUBEVIRT_VM_DIR}/{vm_manifest}"
    vm_template = "cirros-vm-memory.yaml.j2"

    get_logger().log_setup_step("Cleanup and then setup kubevirt environment")
    cleanup_kubevirt_environment(ssh_connection)

    def cleanup() -> None:
        """Clean up VM and kubevirt environment."""
        get_logger().log_teardown_step(f"Delete VM {vm_name}")
        KubectlDeleteVmKeywords(ssh_connection).delete_vm(vm_name, ignore_not_found=True)
        get_logger().log_teardown_step("Removing kubevirt application if not already removed")
        cleanup_kubevirt_environment(ssh_connection)

    request.addfinalizer(cleanup)

    get_logger().log_setup_step("Setting up kubevirt environment")
    setup_kubevirt_environment(ssh_connection)

    get_logger().log_setup_step("Setting up registry secret for image pulls in default namespace")
    setup_registry_secret(ssh_connection, request, namespace="default")

    get_logger().log_test_case_step("Copy VM yaml file to controller")
    FileKeywords(ssh_connection).create_directory(KUBEVIRT_VM_DIR)
    YamlKeywords(ssh_connection).generate_yaml_file_from_template(
        get_stx_resource_path(f"resources/cloud_platform/containers/kubevirt/{vm_template}"),
        {"vm_name": vm_name, "memory": "16Gi"},
        vm_manifest,
        KUBEVIRT_VM_DIR,
    )

    get_logger().log_test_case_step(f"Deploy VM {vm_name} with 16Gi memory")
    KubectlFileApplyKeywords(ssh_connection).apply_resource_from_yaml(remote_yaml_path)

    get_logger().log_test_case_step(f"Verify the status of VM {vm_name}")
    kubectl_vm = KubectlGetVmKeywords(ssh_connection)
    kubectl_vm.wait_for_vm_status(vm_name, "Running", timeout=180)

    get_logger().log_test_case_step(f"Verify the IP and controller of VM {vm_name}")
    kubectl_vmi = KubectlGetVmiKeywords(ssh_connection)
    kubectl_vmi.wait_for_vmi_ready(vm_name, timeout=60)

    get_logger().log_test_case_step(f"Waiting for VM {vm_name} guest OS to reach the login prompt")
    VirtctlKeywords(ssh_connection).wait_for_login_prompt(vm_name)

    get_logger().log_test_case_step(f"Verify memory allocation on VM {vm_name}")
    VirtctlKeywords(ssh_connection).check_vm_memory(vm_name, expected_memory_mb=16384)


@mark.p2
def test_launch_vmi_with_serviceaccount_virtiofs(request: FixtureRequest) -> None:
    """Test launching a Fedora VMI with serviceAccount shared via virtiofs filesystem.

    Validates that a VMI can mount the default serviceAccount token dynamically
    via virtiofs. Unlike disk-based sharing, virtiofs propagates serviceAccount
    changes to the VMI without requiring a reboot.

    Note: Live migration is not supported for VMIs using virtiofs.

    Args:
        request (FixtureRequest): Pytest fixture request for teardown registration.

    Test Steps:
        - Cleanup and then setup kubevirt environment
        - Create registry secret for image pulls
        - Enable the ExperimentalVirtiofsSupport feature gate via the KubeVirt CR
        - Deploy VMI with a virtiofs serviceaccount filesystem volume
        - Verify VMI reaches Running state
        - Verify VMI is ready with IP assignment
        - Cleanup: Delete VMI and remove kubevirt application
    """
    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()
    vmi_name = "vmi-fedora"
    vmi_manifest = "vmi-fedora-serviceaccount-fs.yaml"
    remote_yaml_path = f"{KUBEVIRT_VM_DIR}/{vmi_manifest}"
    vmi_namespace = "default"

    get_logger().log_setup_step("Cleanup and then setup kubevirt environment")
    cleanup_kubevirt_environment(ssh_connection)

    def cleanup() -> None:
        """Clean up VMI and kubevirt environment."""
        get_logger().log_teardown_step(f"Delete VMI {vmi_name}")
        KubectlDeleteVmKeywords(ssh_connection).delete_vmi(vmi_name, ignore_not_found=True)
        get_logger().log_teardown_step("Removing kubevirt application if not already removed")
        cleanup_kubevirt_environment(ssh_connection)

    request.addfinalizer(cleanup)

    get_logger().log_setup_step("Setting up kubevirt environment")
    setup_kubevirt_environment(ssh_connection)

    get_logger().log_setup_step("Creating registry secret for image pulls")
    setup_registry_secret(ssh_connection, request, vmi_namespace)

    get_logger().log_test_case_step("Enabling ExperimentalVirtiofsSupport feature gate via KubeVirt CR")
    override_helm_with_feature_gates(ssh_connection)

    get_logger().log_test_case_step("Uploading VMI YAML to remote host")
    file_keywords = FileKeywords(ssh_connection)
    file_keywords.create_directory(KUBEVIRT_VM_DIR)
    file_keywords.upload_file(get_stx_resource_path(f"resources/cloud_platform/containers/kubevirt/{vmi_manifest}"), remote_yaml_path)

    get_logger().log_test_case_step(f"Deploying VMI {vmi_name} with virtiofs serviceaccount filesystem")
    KubectlFileApplyKeywords(ssh_connection).apply_resource_from_yaml(remote_yaml_path)

    get_logger().log_test_case_step(f"Verifying VMI {vmi_name} reaches Running state")
    kubectl_vmi = KubectlGetVmiKeywords(ssh_connection)
    kubectl_vmi.wait_for_vmi_status(vmi_name, "Running", timeout=180)

    get_logger().log_test_case_step(f"Verifying VMI {vmi_name} is ready with IP assignment")
    kubectl_vmi.wait_for_vmi_ready(vmi_name, timeout=60)

    get_logger().log_test_case_step(f"Verifying serviceAccount is shared into VMI {vmi_name} via virtiofs")
    VirtctlKeywords(ssh_connection).verify_virtiofs_serviceaccount_mount(vmi_name)


def launch_jammy_vm(
    ssh_connection: SSHConnection,
    *,
    vm_name: str,
    vm_disk_name: str,
    vm_manifest: str,
    pvc_size: str,
    access_mode: str,
    storage_class: Optional[str],
    create_file: bool = True,
    file_content: Optional[str] = None,
) -> None:
    """Launch a jammy DataVolume VM via CDI upload and verify it is functional.

    Launch a jammy DataVolume VM. The non-migratable variant uses ReadWriteOnce, default
    storage; the migratable variant uses ReadWriteMany cephfs with evictionStrategy
    LiveMigrate. The two differ only in the DataVolume access mode / storage class, the
    VM manifest and names, and the optional file content; everything else (secret setup,
    image rsync, CDI upload, DataVolume phase wait, VM apply, Running waits, functional
    check) is identical and lives here so a fix applies to both.

    Preconditions:
        A reachable image server hosting the jammy cloud image must be configured
        in the app config via kubevirt_image_server, kubevirt_image_server_username,
        kubevirt_image_server_password and kubevirt_jammy_image_path. The image is
        pulled from that server (rsync over SSH); the test fails fast if any of these
        are unset.

    Args:
        ssh_connection (SSHConnection): SSH connection to the active controller.
        vm_name (str): VirtualMachine name.
        vm_disk_name (str): DataVolume (root disk) name.
        vm_manifest (str): VM manifest filename under resources/.../kubevirt.
        pvc_size (str): DataVolume size (e.g. "100Gi").
        access_mode (str): PVC access mode ("ReadWriteOnce" or "ReadWriteMany").
        storage_class (Optional[str]): Storage class name, or None for the cluster default.
        create_file (bool): If True, log into the guest and create a test file
            (functional check).
        file_content (Optional[str]): Content for the created test file. None uses
            create_file_in_vm's default content.
    """
    namespace = "default"
    remote_vm_yaml = f"{KUBEVIRT_VM_DIR}/{vm_manifest}"

    get_logger().log_test_case_step("Uploading jammy VM manifest and rendering the DataVolume manifest to controller")
    FileKeywords(ssh_connection).create_directory(KUBEVIRT_VM_DIR)
    remote_dv_yaml = YamlKeywords(ssh_connection).generate_yaml_file_from_template(
        get_stx_resource_path("resources/cloud_platform/containers/kubevirt/datavolume-template.yaml.j2"),
        {"dv_name": vm_disk_name, "size": pvc_size, "access_mode": access_mode, "storage_class": storage_class},
        f"dv-{vm_disk_name}.yaml",
        KUBEVIRT_VM_DIR,
    )
    FileKeywords(ssh_connection).upload_file(
        get_stx_resource_path(f"resources/cloud_platform/containers/kubevirt/{vm_manifest}"),
        remote_vm_yaml,
    )

    get_logger().log_test_case_step(f"Ensuring registry pull secret is available in namespace {namespace}")
    setup_registry_secret(ssh_connection, namespace=namespace)

    get_logger().log_test_case_step(f"Creating DataVolume {vm_disk_name}")
    KubectlDatavolumeKeywords(ssh_connection).create_datavolume(remote_dv_yaml, vm_disk_name, namespace=namespace, timeout=300)

    VirtctlKeywords(ssh_connection).upload_image_from_server_to_datavolume(
        image_label="jammy",
        image_server_path=ConfigurationManager.get_app_config().get_kubevirt_jammy_image_path(),
        local_dir=KUBEVIRT_VM_DIR,
        pvc_name=vm_disk_name,
        pvc_size=pvc_size,
        access_mode=access_mode,
        namespace=namespace,
        uploadproxy_namespace=CDI_NAMESPACE,
    )

    get_logger().log_test_case_step(f"Verifying DataVolume {vm_disk_name} reached phase Succeeded (image upload complete)")
    KubectlDatavolumeKeywords(ssh_connection).wait_for_datavolume_phase(vm_disk_name, "Succeeded", namespace, 600)

    get_logger().log_test_case_step(f"Deploying jammy VM {vm_name}")
    KubectlFileApplyKeywords(ssh_connection).apply_resource_from_yaml(remote_vm_yaml)

    get_logger().log_test_case_step(f"Verifying jammy VM {vm_name} reaches Running state")
    KubectlGetVmKeywords(ssh_connection).wait_for_vm_and_vmi_running(vm_name, namespace=namespace)

    if create_file:
        # Log into the guest and create a test file to prove the VM is functional. Created
        # imperatively via the console every run (NOT via cloud-init, which only runs on
        # first boot of a fresh DataVolume and is skipped when the disk is reused).
        # The keyword retries the console attach and fails the test if it never reaches the guest.
        get_logger().log_test_case_step(f"Logging into jammy VM {vm_name} and creating a test file (functional check)")
        VirtctlKeywords(ssh_connection).create_file_in_vm(vm_name, username="ubuntu", password="ubuntu", namespace=namespace, content=file_content)


def launch_windows_vm(ssh_connection: SSHConnection) -> None:
    """Launch the Windows Server 2019 VM via CDI upload and verify it is running.

    Shared helper used by the backup/restore and USM-rollback scenarios so the
    "create a Windows VM" step is identical across tests. Copies the Windows image
    from the configured image server, uploads it into a DataVolume via the CDI Upload
    Proxy, applies the VM, exposes RDP (3389) via NodePort, and verifies the VM
    reaches Running with a console accessible.

    Preconditions:
        A reachable image server hosting the Windows Server image must be configured
        in the app config via kubevirt_image_server, kubevirt_image_server_username,
        kubevirt_image_server_password and kubevirt_winserv_image_path. The image is
        pulled from that server (rsync over SSH); the test fails fast if any of these
        are unset.

    Args:
        ssh_connection (SSHConnection): SSH connection to the active controller.
    """
    vm_name = WINDOWS_VM_NAME
    vm_disk_name = WINDOWS_VM_DISK_NAME
    rdp_service_name = f"{vm_name}-rdp"
    pvc_size = "100Gi"
    access_mode = "ReadWriteOnce"
    vm_manifest = WINDOWS_VM_MANIFEST
    remote_vm_yaml = f"{KUBEVIRT_VM_DIR}/{vm_manifest}"

    get_logger().log_test_case_step("Uploading Windows VM manifest and rendering the DataVolume manifest to controller")
    FileKeywords(ssh_connection).create_directory(KUBEVIRT_VM_DIR)
    remote_dv_yaml = YamlKeywords(ssh_connection).generate_yaml_file_from_template(
        get_stx_resource_path("resources/cloud_platform/containers/kubevirt/datavolume-template.yaml.j2"),
        {"dv_name": vm_disk_name, "size": pvc_size, "access_mode": access_mode, "storage_class": None},
        f"dv-{vm_disk_name}.yaml",
        KUBEVIRT_VM_DIR,
    )
    FileKeywords(ssh_connection).upload_file(
        get_stx_resource_path(f"resources/cloud_platform/containers/kubevirt/{vm_manifest}"),
        remote_vm_yaml,
    )

    get_logger().log_test_case_step(f"Creating DataVolume {vm_disk_name}")
    KubectlDatavolumeKeywords(ssh_connection).create_datavolume(remote_dv_yaml, vm_disk_name, namespace=CDI_NAMESPACE, timeout=300)

    VirtctlKeywords(ssh_connection).upload_image_from_server_to_datavolume(
        image_label="Windows",
        image_server_path=ConfigurationManager.get_app_config().get_kubevirt_winserv_image_path(),
        local_dir=KUBEVIRT_VM_DIR,
        pvc_name=vm_disk_name,
        pvc_size=pvc_size,
        access_mode=access_mode,
        namespace=CDI_NAMESPACE,
        uploadproxy_namespace=CDI_NAMESPACE,
    )

    get_logger().log_test_case_step(f"Ensuring registry pull secret is available in namespace {CDI_NAMESPACE}")
    setup_registry_secret(ssh_connection, namespace=CDI_NAMESPACE)

    get_logger().log_test_case_step(f"Deploying Windows VM {vm_name}")
    KubectlFileApplyKeywords(ssh_connection).apply_resource_from_yaml(remote_vm_yaml)

    get_logger().log_test_case_step(f"Exposing VM {vm_name} RDP (3389) via NodePort service")
    VirtctlKeywords(ssh_connection).expose_vm(vm_name, rdp_service_name, port=3389, target_port=3389, service_type="NodePort", namespace=CDI_NAMESPACE)

    get_logger().log_test_case_step(f"Verifying Windows VM {vm_name} reaches Running state with an accessible console")
    verify_windows_vm_running(ssh_connection)


def verify_windows_vm_running(ssh_connection: SSHConnection) -> None:
    """Verify the Windows VM recovers to Running with an accessible console.

    Args:
        ssh_connection (SSHConnection): SSH connection to the active controller.
    """
    vm_name = WINDOWS_VM_NAME
    KubectlGetVmKeywords(ssh_connection).wait_for_vm_and_vmi_running(vm_name, namespace=CDI_NAMESPACE, ready_timeout=120)
    VirtctlKeywords(ssh_connection).verify_vm_console_accessible(vm_name, namespace=CDI_NAMESPACE)


def verify_jammy_vm_running(
    ssh_connection: SSHConnection,
    *,
    vm_name: str,
    vm_disk_name: str,
    verify_file: bool = True,
    file_content: Optional[str] = None,
) -> None:
    """Verify a jammy VM recovered to Running with DataVolume Succeeded and data intact.

    Verify a jammy VM recovered to Running. The non-migratable and migratable
    variants differ only in the VM/disk names and the expected test-file content.

    Args:
        ssh_connection (SSHConnection): SSH connection to the active controller.
        vm_name (str): VirtualMachine name.
        vm_disk_name (str): DataVolume (root disk) name.
        verify_file (bool): If True, verify the test file persisted in the guest.
        file_content (Optional[str]): Expected content of the persisted test file. None
            uses verify_file_in_vm's default content.
    """
    namespace = "default"
    # DataVolume (uploaded image) must still be Succeeded after restore (state
    # from the pre-backup create steps must be unchanged).
    KubectlDatavolumeKeywords(ssh_connection).wait_for_datavolume_phase(vm_disk_name, "Succeeded", namespace, 600)
    KubectlGetVmKeywords(ssh_connection).wait_for_vm_and_vmi_running(vm_name, namespace=namespace)
    if verify_file:
        # The keyword retries the console attach and fails the test if it never reaches the
        # guest, so the in-guest file check always runs.
        VirtctlKeywords(ssh_connection).verify_file_in_vm(vm_name, username="ubuntu", password="ubuntu", namespace=namespace, content=file_content)


def setup_remote_management_clients(ssh_connection: SSHConnection, request: FixtureRequest) -> None:
    """
    Configure the remote management prerequisites for KubeVirt VMs.

    Implements the automatable portion of the StarlingX "Set up remote management
    of VMs" procedure.

    Configure kubectl:
      - create the 'admin-user' ClusterRoleBinding granting cluster-admin
      - verify the ClusterRoleBinding exists
      - verify kubectl access (nodes report Ready)
    Configure virtctl:
      - verify the virtctl client is installed and on PATH

    Out of scope (cannot be driven from a controller SSH session, and NOT faked):
    installing kubectl/helm/virtctl/virt-viewer on a separate remote operator
    workstation, retrieving an OIDC (dex) token, and the virt-viewer graphical
    console, which all require a remote X workstation with oidc-auth-apps
    configured. The framework only drives the StarlingX controller via SSH, so
    those workstation-side steps remain manual.

    Args:
        ssh_connection (SSHConnection): SSH connection to active controller.
        request (FixtureRequest): Pytest request object for registering teardown.
    """
    rolebinding_name = "kubevirt-remote-mgmt-test-rolebinding"
    rolebinding_yaml = "admin-user-rolebinding.yaml"
    remote_rolebinding_path = f"{KUBEVIRT_VM_DIR}/{rolebinding_yaml}"

    # Register the cleanup before creating the binding so a partial setup is still torn
    # down (the delete uses --ignore-not-found, so it is safe if creation never happened).
    def teardown_rolebinding():
        get_logger().log_teardown_step(f"Deleting ClusterRoleBinding {rolebinding_name}")
        KubectlCreateClusterRoleBindingKeywords(ssh_connection).cleanup_clusterrolebinding(rolebinding_name)

    request.addfinalizer(teardown_rolebinding)

    get_logger().log_info("Creating admin-user ClusterRoleBinding for remote kubectl/helm access")
    FileKeywords(ssh_connection).create_directory(KUBEVIRT_VM_DIR)
    FileKeywords(ssh_connection).upload_file(
        get_stx_resource_path(f"resources/cloud_platform/containers/kubevirt/{rolebinding_yaml}"),
        remote_rolebinding_path,
    )
    KubectlFileApplyKeywords(ssh_connection).apply_resource_from_yaml(remote_rolebinding_path)

    get_logger().log_info(f"Verifying ClusterRoleBinding {rolebinding_name} exists")
    rb_exists = KubectlCreateClusterRoleBindingKeywords(ssh_connection).clusterrolebinding_exists(rolebinding_name)
    validate_equals(rb_exists, True, f"ClusterRoleBinding {rolebinding_name} should exist")

    get_logger().log_info("Verifying kubectl remote-style access (kubectl get nodes)")
    nodes = KubectlNodesKeywords(ssh_connection).get_kubectl_nodes().get_nodes()
    ready_nodes = [node.get_name() for node in nodes if node.get_status() == "Ready"]
    get_logger().log_info(f"Ready nodes: {ready_nodes}")
    validate_equals(len(ready_nodes) > 0, True, "kubectl get nodes should list at least one node with status exactly 'Ready'")

    get_logger().log_info("Verifying virtctl client is installed and on PATH")
    WhichKeywords(ssh_connection).which_process("virtctl")

    # The following StarlingX doc steps require a separate remote operator
    # workstation (with X Windows, and oidc-auth-apps/dex configured) and cannot be
    # driven from this controller SSH session. They are logged here so the doc
    # procedure is fully accounted for, and MUST be performed manually:
    #   - Retrieve an OIDC (dex) authentication token
    #   - On the remote workstation: install kubectl, set up ~/.kube/config, test access
    #   - On the remote workstation: install the virtctl binary
    #   - On the remote workstation: use virt-viewer for the graphical VM console
    get_logger().log_info("MANUAL (remote workstation, out of automation scope): OIDC dex token retrieval; remote kubectl/helm/virtctl binary install and kubeconfig setup; virt-viewer graphical console. Requires a remote X workstation with oidc-auth-apps.")


@mark.p3
def test_setup_remote_management_of_vms(request: FixtureRequest):
    """
    Test setting up remote management of a VM launched with dedicated CPU placement.

    Covers the automatable portion of the StarlingX "Set up remote management of VMs"
    procedure.

    Launches a VM with 'dedicatedCpuPlacement: true' in the VM spec and verifies it
    can be remotely managed. The VM exposes SSH (port 22) via masquerade networking
    on the pod network. This test configures remote management clients (admin-user
    ClusterRoleBinding, kubectl/virtctl/helm), enables the CPUManager feature gate
    via the KubeVirt CR, enables the host static CPU Manager policy, deploys the VM
    with dedicatedCpuPlacement, verifies it reaches Running state with dedicated CPU
    pinning on the host, and verifies remote management access via the virtctl
    console.

    Note:
        The doc steps that require a separate remote operator workstation are out
        of scope for this controller-driven test and must be done manually:
        installing kubectl/helm/virtctl/virt-viewer ON THE REMOTE HOST, retrieving
        an OIDC (dex) token, remote kubeconfig setup, and the virt-viewer graphical
        console. The framework only drives the StarlingX controller via SSH, so
        there is no remote workstation to connect to.

    Args:
        request (FixtureRequest): Pytest fixture request for teardown registration.

    Preconditions:
        - At least one host has the worker subfunction
        - If no worker already has kube-cpu-mgr-policy=static, the lab allows one worker to be
          locked and unlocked to enable it (the label is left in place afterwards)

    Setup:
        - Cleanup and set up the kubevirt environment
        - Create the registry secret for image pulls

    Test Steps:
        1. Set up remote management clients (StarlingX doc procedure, controller side):
           create the admin-user ClusterRoleBinding, verify kubectl access (nodes Ready),
           verify the virtctl client is on PATH
        2. Apply the KubeVirt CR with the CPUManager feature gate
        3. Enable the host static CPU Manager policy and the KubeVirt CPU Manager
           (kube-cpu-mgr-policy=static, kubevirt.io/cpumanager=true)
        4. Upload the VM manifest to the controller
        5. Deploy the VM with dedicatedCpuPlacement: true
        6. Verify the VM and VMI reach Running and the VMI is ready
        7. Verify dedicated CPU pinning on the host
        8. Verify remote management access via the virtctl console

    Teardown:
        - Unlock any host left locked by the CPU Manager policy step
        - Delete the admin-user ClusterRoleBinding
        - Delete the registry pull secret
        - Delete the VM and the remote VM directory
        - Clean up the kubevirt environment
    """
    vm_name = "vm-remote-mgmt"
    vm_yaml_resource = "resources/cloud_platform/containers/kubevirt/cirros-vm-remote-mgmt.yaml"
    remote_yaml_path = f"{KUBEVIRT_VM_DIR}/cirros-vm-remote-mgmt.yaml"
    vm_namespace = "default"

    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()

    get_logger().log_setup_step("Cleanup kubevirt environment")
    cleanup_kubevirt_environment(ssh_connection)

    # Separate finalizers (pytest runs them in LIFO order, each even if a previous one
    # raised): if setup failed before KubeVirt was installed, deleting the VM raises
    # ("no resource type vm"), but the kubevirt environment cleanup must still run.
    def teardown_kubevirt_environment():
        get_logger().log_teardown_step("Cleaning up kubevirt environment")
        cleanup_kubevirt_environment(ssh_connection)

    request.addfinalizer(teardown_kubevirt_environment)

    def teardown_vm():
        get_logger().log_teardown_step(f"Deleting VM {vm_name}")
        KubectlDeleteVmKeywords(ssh_connection).delete_vm(vm_name, ignore_not_found=True)

        get_logger().log_teardown_step("Cleaning up remote VM directory")
        FileKeywords(ssh_connection).delete_directory(KUBEVIRT_VM_DIR)

    request.addfinalizer(teardown_vm)

    get_logger().log_setup_step("Setting up kubevirt environment")
    setup_kubevirt_environment(ssh_connection)

    get_logger().log_setup_step("Creating registry secret for image pulls")
    setup_registry_secret(ssh_connection, request, vm_namespace)

    get_logger().log_test_case_step("Setting up remote management clients (admin-user rolebinding, kubectl/virtctl/helm)")
    setup_remote_management_clients(ssh_connection, request)

    get_logger().log_test_case_step("Applying KubeVirt CR with feature gates")
    override_helm_with_feature_gates(ssh_connection)

    get_logger().log_test_case_step("Enabling the host static CPU Manager policy and the KubeVirt CPU Manager")
    ensure_kubevirt_cpumanager_enabled(ssh_connection, request)

    get_logger().log_test_case_step("Uploading the VM manifest to the controller")
    file_keywords = FileKeywords(ssh_connection)
    file_keywords.create_directory(KUBEVIRT_VM_DIR)
    file_keywords.upload_file(get_stx_resource_path(vm_yaml_resource), remote_yaml_path)

    get_logger().log_test_case_step(f"Deploying VM {vm_name} with dedicatedCpuPlacement")
    # The virt-api mutating webhook must be serving before creating a VM, otherwise
    # 'kubectl apply' fails with a webhook 'connection refused'. Restarting
    # virt-handler earlier can briefly disrupt virt-api, so wait for it to be Ready.
    KubectlWaitPodKeywords(ssh_connection).wait_for_pods_ready(label="kubevirt.io=virt-api", namespace=KUBEVIRT_NAMESPACE, timeout=180)
    KubectlFileApplyKeywords(ssh_connection).apply_resource_from_yaml(remote_yaml_path)

    get_logger().log_test_case_step(f"Verifying VM {vm_name} and its VMI reach Running and the VMI is ready")
    KubectlGetVmKeywords(ssh_connection).wait_for_vm_and_vmi_running(vm_name, namespace=vm_namespace, vm_timeout=120, vmi_timeout=120, ready_timeout=60)

    get_logger().log_test_case_step(f"Verifying VM {vm_name} is using dedicated CPU placement")
    verify_vm_dedicated_cpus(ssh_connection, vm_name, expected_cpu_count=2)

    get_logger().log_test_case_step(f"Verifying remote management access to VM {vm_name} via virtctl console")
    # Right after the VM comes up (and after the earlier virt-handler restart) the
    # virt-api console endpoint can briefly return 'connection refused', so poll until
    # the console connects. The keyword bounds each attempt and returns False (logging
    # the console output) while it cannot connect yet, and raises at once if virtctl or
    # the VM is missing, so the poll only waits on transient failures.
    virtctl = VirtctlKeywords(ssh_connection)

    validate_equals_with_retry(
        function_to_execute=lambda: virtctl.is_vm_console_accessible(vm_name),
        expected_value=True,
        validation_description=f"virtctl console to {vm_name} should connect (remote management access)",
        timeout=180,
        polling_sleep_time=10,
    )


@mark.p3
def test_launch_vm_windows(request: FixtureRequest):
    """Launch a Windows Server 2019 VM via CDI upload and verify it is reachable.

    Uploads a Windows Server 2019 image into a DataVolume via the CDI Upload Proxy,
    launches the VM, exposes RDP (3389) via a NodePort service, and verifies the VM
    reaches Running with a console accessible.

    The Windows image (winserv2019.qcow2.tar.gz) location is provided via the
    kubevirt_image_server* app config; CDI image-upload consumes the .tar.gz directly.

    Args:
        request (FixtureRequest): Pytest fixture request for teardown registration.

    Preconditions:
        - The KubeVirt image server, its credentials and the Windows image path are set in the
          app config (kubevirt_image_server, kubevirt_image_server_username,
          kubevirt_image_server_password, kubevirt_winserv_image_path)

    Setup:
        - Cleanup and set up the kubevirt environment

    Test Steps:
        1. Upload the winserv2019 VM manifest and render the winserv2019-disk DataVolume
           manifest to the controller
        2. Create the winserv2019-disk DataVolume (upload target)
        3. Copy the Windows image from the configured image server
        4. Upload the Windows image into the DataVolume via CDI
        5. Delete the local copy of the image to free disk space
        6. Ensure the registry pull secret is available in the cdi namespace
        7. Apply the winserv2019 VirtualMachine manifest
        8. Expose the VM RDP port (3389) via a NodePort service
        9. Verify the VM and VMI reach Running and the VM console is accessible

    Teardown (one finalizer each, so a failed delete does not skip the rest):
        - Delete the winserv2019 VM
        - Delete its RDP service
        - Delete the winserv2019-disk DataVolume
        - Delete the remote VM directory
        - Clean up the kubevirt environment (VMs, kubevirt-app, registry pull secret, virtctl)
    """
    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()

    vm_name = WINDOWS_VM_NAME
    vm_disk_name = WINDOWS_VM_DISK_NAME
    rdp_service_name = f"{vm_name}-rdp"

    get_logger().log_setup_step("Cleanup kubevirt environment")
    cleanup_kubevirt_environment(ssh_connection)

    # One finalizer per resource: pytest runs finalizers in LIFO order and runs each one
    # even if an earlier one raised, so a failed delete (e.g. "no resource type" when setup
    # failed before KubeVirt/CDI were installed) cannot skip the others. They are registered
    # in reverse of the order they run: VM, RDP service, DataVolume, remote VM directory,
    # then the kubevirt environment.
    def teardown_kubevirt_environment():
        get_logger().log_teardown_step("Cleaning up kubevirt environment")
        cleanup_kubevirt_environment(LabConnectionKeywords().get_active_controller_ssh())

    request.addfinalizer(teardown_kubevirt_environment)

    def teardown_remote_vm_dir():
        get_logger().log_teardown_step("Cleaning up remote VM directory")
        FileKeywords(LabConnectionKeywords().get_active_controller_ssh()).delete_directory(KUBEVIRT_VM_DIR)

    request.addfinalizer(teardown_remote_vm_dir)

    def teardown_datavolume():
        get_logger().log_teardown_step(f"Deleting DataVolume {vm_disk_name}")
        KubectlDatavolumeKeywords(LabConnectionKeywords().get_active_controller_ssh()).delete_datavolume(vm_disk_name, namespace=CDI_NAMESPACE)

    request.addfinalizer(teardown_datavolume)

    def teardown_rdp_service():
        get_logger().log_teardown_step(f"Deleting RDP service {rdp_service_name}")
        KubectlDeleteServiceKeywords(LabConnectionKeywords().get_active_controller_ssh()).delete_service(rdp_service_name, namespace=CDI_NAMESPACE, ignore_not_found=True)

    request.addfinalizer(teardown_rdp_service)

    def teardown_vm():
        get_logger().log_teardown_step(f"Deleting VM {vm_name}")
        KubectlDeleteVmKeywords(LabConnectionKeywords().get_active_controller_ssh()).delete_vm(vm_name, namespace=CDI_NAMESPACE, ignore_not_found=True)

    request.addfinalizer(teardown_vm)

    get_logger().log_setup_step("Setting up kubevirt environment")
    setup_kubevirt_environment(ssh_connection)

    launch_windows_vm(ssh_connection)
