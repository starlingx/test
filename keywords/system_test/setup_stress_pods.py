import os
from datetime import datetime, timezone
from time import time
from typing import Any, List, Optional, Tuple

from config.configuration_manager import ConfigurationManager
from framework.logging.automation_logger import get_logger
from framework.resources.resource_finder import get_stx_resource_path
from framework.validation.validation import validate_equals
from keywords.docker.images.docker_images_keywords import DockerImagesKeywords
from keywords.docker.images.docker_load_image_keywords import DockerLoadImageKeywords
from keywords.docker.login.docker_login_keywords import DockerLoginKeywords
from keywords.cloud_platform.system.host.system_host_list_keywords import SystemHostListKeywords
from keywords.files.file_keywords import FileKeywords
from keywords.k8s.deployments.kubectl_get_deployments_keywords import KubectlGetDeploymentsKeywords
from keywords.k8s.deployments.kubectl_scale_deployements_keywords import KubectlScaleDeploymentsKeywords
from keywords.k8s.namespace.kubectl_create_namespace_keywords import KubectlCreateNamespacesKeywords
from keywords.k8s.namespace.kubectl_delete_namespace_keywords import KubectlDeleteNamespaceKeywords
from keywords.k8s.namespace.kubectl_get_namespaces_keywords import KubectlGetNamespacesKeywords
from keywords.k8s.pods.kubectl_apply_pods_keywords import KubectlApplyPodsKeywords
from keywords.k8s.pods.kubectl_get_pods_keywords import KubectlGetPodsKeywords
from keywords.k8s.secret.kubectl_create_secret_keywords import KubectlCreateSecretsKeywords

# Number of stress pods to deploy per worker-capable node (a node is worker-capable
# if it has the 'worker' subfunction, which includes AIO controllers).
PODS_PER_WORKER = 30

# Scale labs (more worker-capable nodes than this) use the fixed SCALE_LAB_REPLICAS plan instead of
# PODS_PER_WORKER, because the hugepage and SR-IOV deployments cannot grow with the worker count.
SCALE_LAB_WORKER_THRESHOLD = 40

# Replicas per deployment on a scale lab, as run on a Standard system with 100 workers.
# Totals: small 2400, mixed 2700, large 2700, stress 2400. Deployments not listed use an even split.
SCALE_LAB_REPLICAS = {
    "small": 1800,
    "sriov-small": 600,
    "huge-1g-mixed": 240,
    "sriov-mixed": 240,
    "besteffort-mixed": 740,
    "burstable-stress-mixed": 740,
    "guaranteed-fio-mixed": 740,
    "huge-1g-large": 240,
    "sriov-large": 240,
    "besteffort-large": 740,
    "burstable-stress-large": 740,
    "guaranteed-fio-large": 740,
    "huge-1g": 240,
    "sriov-io-stressor": 240,
    "besteffort": 640,
    "burstable-random-stressor": 640,
    "guaranteed-cpu-stressor": 640,
}


class SetupStressPods:
    """
    Class for setting up stress pods for benchmark testing.

    This class provides functionality to deploy, scale, and manage stress pods
    for various benchmark types including mixed, large, small, and stress tests.
    """

    def __init__(self, ssh_connection: Any) -> None:
        """
        Initialize the SetupStressPods class.

        Args:
            ssh_connection (Any): SSH connection to the target system
        """
        self.ssh_connection = ssh_connection
        self.file_keywords = FileKeywords(ssh_connection)
        self.images = ["gcr.io/kubernetes-e2e-test-images/resource-consumer:1.4", "alexeiled/stress-ng", "centos/tools:latest", "xridge/fio:latest"]
        # scale_factor is the TOTAL number of stress pods to deploy, computed dynamically as
        # PODS_PER_WORKER x (number of worker-capable nodes). A node is worker-capable if it has
        # the 'worker' subfunction, which includes AIO controllers. Example: an AIO-DX with 10
        # workers has 12 worker-capable nodes -> 30 x 12 = 360 pods.
        worker_count = len(SystemHostListKeywords(ssh_connection).get_workers())
        self.pods_per_worker = PODS_PER_WORKER
        self.scale_factor = PODS_PER_WORKER * worker_count
        self.scale_lab = worker_count > SCALE_LAB_WORKER_THRESHOLD
        if self.scale_lab:
            get_logger().log_info(f"Scale lab ({worker_count} worker-capable nodes > {SCALE_LAB_WORKER_THRESHOLD}): deployments use the SCALE_LAB_REPLICAS plan")
        else:
            get_logger().log_info(f"Stress pod scale_factor = {PODS_PER_WORKER} pods/worker x {worker_count} worker-capable nodes = {self.scale_factor} total pods")
        self.services_path = "resources/cloud_platform/system_test/pod_scaling/services"
        self.deployments_path = "resources/cloud_platform/system_test/pod_scaling/deployments"
        # Naive UTC time at which the first image push finished; resource metric
        # windows start here so they exclude file upload, namespace cleanup and image push.
        self.measurement_start_utc: Optional[datetime] = None

    def is_scale_lab(self) -> bool:
        """
        Check whether the system is a scale lab that uses the SCALE_LAB_REPLICAS plan.

        Returns:
            bool: True when the system has more than SCALE_LAB_WORKER_THRESHOLD worker-capable nodes.
        """
        return self.scale_lab

    def get_measurement_start_utc(self) -> Optional[datetime]:
        """
        Get the start time of the resource metric window.

        This is the naive UTC time at which the first image push to the local
        registry finished, so a metric window starting here covers only the pod
        deployment and scaling operations.

        Returns:
            Optional[datetime]: Naive UTC start time, or None if no image push has run yet.
        """
        return self.measurement_start_utc

    def setup_stress_pods(self, benchmark: str, namespace: Optional[str] = None, preserve_namespaces: Optional[List[str]] = None) -> Tuple[float, float]:
        """
        Set up and scale stress pods for benchmark testing.

        Args:
            benchmark (str): The benchmark type to set up
            namespace (Optional[str]): The Kubernetes namespace to use.
                Defaults to '{benchmark}-benchmark' if not provided.
            preserve_namespaces (Optional[List[str]]): Benchmark namespaces that must not be
                deleted by the stale-namespace cleanup (e.g. a background load namespace).
                Defaults to None, meaning every stale benchmark namespace is deleted.

        Returns:
            Tuple[float, float]: Tuple of deploy time and scale up time in seconds
        """
        if namespace is None:
            namespace = f"{benchmark}-benchmark"
        local_services_dir = get_stx_resource_path(self.services_path)
        remote_services_dir = "/tmp/system_test/services"
        local_deployments_dir = get_stx_resource_path(f"{self.deployments_path}/{benchmark}")
        remote_deployments_dir = f"/tmp/system_test/deployments/{benchmark}"

        self._setup_upload_files(local_services_dir, remote_services_dir, local_deployments_dir, remote_deployments_dir)

        get_logger().log_info(f"Creating namespace '{namespace}'...")
        ns_creator = KubectlCreateNamespacesKeywords(self.ssh_connection)
        raw_namespace_obj = KubectlGetNamespacesKeywords(self.ssh_connection).get_namespaces()
        namespace_objs = raw_namespace_obj.get_namespaces()
        existing_namespaces = [ns.get_name() for ns in namespace_objs]

        ns_destroyer = KubectlDeleteNamespaceKeywords(self.ssh_connection)
        ns_getter = KubectlGetNamespacesKeywords(self.ssh_connection)
        preserved = preserve_namespaces or []
        for namespace_ in existing_namespaces:
            if namespace_ in preserved:
                get_logger().log_info(f"Preserving benchmark namespace: {namespace_}")
                continue
            if "-benchmark" in namespace_:
                get_logger().log_info(f"Cleaning up stale benchmark namespace: {namespace_}")
                ns_destroyer.delete_namespace(namespace_)
                ns_getter.wait_for_namespace_deleted(namespace_)

        ns_creator.create_namespaces(namespace)
        self._setup_docker_registry(namespace, self.images)

        get_logger().log_info("Apply services YAMLs....")
        service_files = self.file_keywords.get_files_in_dir(remote_services_dir)
        pod_applier = KubectlApplyPodsKeywords(self.ssh_connection)
        for svc_yaml in service_files:
            pod_applier.apply_from_yaml(f"{remote_services_dir}/{svc_yaml}", namespace=namespace)

        get_logger().log_info("Apply deployment YAMLs and calculate time....")
        pod_getter = KubectlGetPodsKeywords(self.ssh_connection)
        deployment_files = self.file_keywords.get_files_in_dir(remote_deployments_dir)
        start_deploy = time()
        for dep_yaml in deployment_files:
            pod_applier.apply_from_yaml(f"{remote_deployments_dir}/{dep_yaml}", namespace=namespace)

        validate_equals(pod_getter.wait_for_all_pods_status(expected_statuses=["Running", "Completed"]), True, "Logs reached expected state")
        deploy_time = time() - start_deploy
        get_logger().log_info(f"Time to deploy pods for the first time: {deploy_time:.2f} seconds")

        get_logger().log_info("Scaling up all deployments and calculating time...")
        scale_up_time = self.scale_deployments(self.scale_factor, namespace)
        get_logger().log_info(f"Time to scale up pods: {scale_up_time:.2f} seconds")

        return deploy_time, scale_up_time

    def deploy_stress_pods(self, benchmark: str, namespace: Optional[str] = None) -> Tuple[float, float]:
        """
        Set up stress pods for benchmark testing.

        Args:
            benchmark (str): The benchmark type to set up
            namespace (Optional[str]): The Kubernetes namespace to use.
                Defaults to '{benchmark}-benchmark' if not provided.

        Returns:
            Tuple[float, float]: Tuple of deploy time and scale up time in seconds
        """
        if namespace is None:
            namespace = f"{benchmark}-benchmark"
        local_services_dir = get_stx_resource_path(self.services_path)
        remote_services_dir = "/tmp/system_test/services"
        local_deployments_dir = get_stx_resource_path(f"{self.deployments_path}/{benchmark}")
        remote_deployments_dir = f"/tmp/system_test/deployments/{benchmark}"

        self._setup_upload_files(local_services_dir, remote_services_dir, local_deployments_dir, remote_deployments_dir)

        get_logger().log_info(f"Creating namespace '{namespace}'...")
        ns_creator = KubectlCreateNamespacesKeywords(self.ssh_connection)
        raw_namespace_obj = KubectlGetNamespacesKeywords(self.ssh_connection).get_namespaces()
        namespace_objs = raw_namespace_obj.get_namespaces()
        existing_namespaces = [ns.get_name() for ns in namespace_objs]
        if namespace in existing_namespaces:
            ns_destroyer = KubectlDeleteNamespaceKeywords(self.ssh_connection)
            ns_destroyer.delete_namespace(namespace)
            get_logger().log_info(f"Waiting for namespace '{namespace}' to be fully deleted...")
            KubectlGetNamespacesKeywords(self.ssh_connection).wait_for_namespace_deleted(namespace)
        ns_creator.create_namespaces(namespace)

        self._setup_docker_registry(namespace, self.images)

        get_logger().log_info("Apply services YAMLs....")
        service_files = self.file_keywords.get_files_in_dir(remote_services_dir)
        pod_applier = KubectlApplyPodsKeywords(self.ssh_connection)
        for svc_yaml in service_files:
            pod_applier.apply_from_yaml(f"{remote_services_dir}/{svc_yaml}", namespace=namespace)

        get_logger().log_info("Apply deployment YAMLs and calculate time....")
        pod_getter = KubectlGetPodsKeywords(self.ssh_connection)
        deployment_files = self.file_keywords.get_files_in_dir(remote_deployments_dir)
        start_deploy = time()
        for dep_yaml in deployment_files:
            pod_applier.apply_from_yaml(f"{remote_deployments_dir}/{dep_yaml}", namespace=namespace)

        validate_equals(pod_getter.wait_for_all_pods_status(expected_statuses=["Running", "Completed"]), True, "Logs reached expected state")
        deploy_time = time() - start_deploy
        get_logger().log_info(f"Time to deploy pods for the first time: {deploy_time:.2f} seconds")

        return deploy_time

    def _setup_upload_files(self, local_services_dir: str, remote_services_dir: str, local_deployments_dir: str, remote_deployments_dir: str) -> None:
        """
        Upload necessary files to the controller node for the pod scaling test.

        Args:
            local_services_dir (str): Path to the local directory containing service YAML files
            remote_services_dir (str): Path to the remote directory where service YAML files will be uploaded
            local_deployments_dir (str): Path to the local directory containing deployment YAML files
            remote_deployments_dir (str): Path to the remote directory where deployment YAML files will be uploaded
        """
        get_logger().log_info("Uploading service yaml files ...")
        self.file_keywords.create_directory(remote_services_dir)
        for filename in os.listdir(local_services_dir):
            local_file = os.path.join(local_services_dir, filename)
            remote_file = f"{remote_services_dir}/{filename}"
            if os.path.isfile(local_file):
                self.file_keywords.upload_file(local_file, remote_file, overwrite=True)

        get_logger().log_info("Uploading deployment yaml files ...")
        self.file_keywords.create_directory(remote_deployments_dir)
        for filename in os.listdir(local_deployments_dir):
            local_file = os.path.join(local_deployments_dir, filename)
            remote_file = f"{remote_deployments_dir}/{filename}"
            if os.path.isfile(local_file):
                self.file_keywords.upload_file(local_file, remote_file, overwrite=True)

        get_logger().log_info("Uploading netdef yaml files ...")
        local_netdef_file = get_stx_resource_path("resources/cloud_platform/system_test/pod_scaling/netdef-data0.yaml")
        self.file_keywords.upload_file(local_netdef_file, f"{remote_deployments_dir}/netdef-data0.yaml", overwrite=True)

    def _setup_docker_registry(self, namespace: str, images: List[str]) -> None:
        """
        Set up the local Docker registry by pulling, tagging, and pushing necessary images.

        Args:
            namespace (str): Kubernetes namespace
            images (List[str]): List of Docker images to process
        """
        docker_config = ConfigurationManager.get_docker_config()
        local_registry = docker_config.get_local_registry()
        registry_url = local_registry.get_registry_url()
        registry_user = local_registry.get_user_name()
        registry_pass = local_registry.get_password()

        get_logger().log_test_case_step(f"Creating secrets for namespace {namespace}")
        secret_creator = KubectlCreateSecretsKeywords(self.ssh_connection)
        secret_creator.create_secret_for_registry(local_registry, "regcred", namespace=namespace)

        docker_login = DockerLoginKeywords(self.ssh_connection)
        docker_login.login(registry_user, registry_pass, registry_url)

        docker_images = DockerImagesKeywords(self.ssh_connection)
        docker_loader = DockerLoadImageKeywords(self.ssh_connection)

        get_logger().log_test_case_step(f"Pull, tag and push images to {registry_url}")
        for image in images:
            get_logger().log_info(f"Processing image: {image}")
            docker_images.pull_image(image)
            tagged_image = f"{registry_url}/{image}"
            docker_loader.tag_docker_image_for_registry(image, image, local_registry)
            docker_loader.push_docker_image_to_registry(image, local_registry)
            get_logger().log_info(f"Successfully pushed {image} to {tagged_image}")

        # Keep the first push only, so tests that push more than once still measure from the first deploy.
        if self.measurement_start_utc is None:
            self.measurement_start_utc = datetime.now(timezone.utc).replace(tzinfo=None)
            get_logger().log_info(f"Metric measurement start (UTC): {self.measurement_start_utc}")

    def scale_deployments(self, replicas: int, namespace: str) -> float:
        """
        Scale all deployments in the specified namespace according to replicas.

        On a scale lab, deployments listed in SCALE_LAB_REPLICAS are scaled to their plan value instead
        of an even split of replicas. Scaling to 0 is not changed.

        Args:
            replicas (int): The desired number of replicas for each deployment
            namespace (str): The Kubernetes namespace containing the deployments

        Returns:
            float: The time taken to scale the deployments
        """
        pod_getter = KubectlGetPodsKeywords(self.ssh_connection)
        pod_scaler = KubectlScaleDeploymentsKeywords(self.ssh_connection)
        deployments_obj = KubectlGetDeploymentsKeywords(self.ssh_connection).get_deployments(namespace=namespace)
        deployments = deployments_obj.get_deployments()
        start_scale = time()
        for deployment in deployments:
            deployment_replicas = int(replicas / len(deployments))
            if self.scale_lab and replicas > 0:
                deployment_replicas = SCALE_LAB_REPLICAS.get(deployment.get_name(), deployment_replicas)
            pod_scaler.scale_deployment(deployment.get_name(), replicas=deployment_replicas, namespace=namespace)
        assert pod_getter.wait_for_all_pods_status(expected_statuses=["Running", "Completed"])
        scale_time = time() - start_scale

        return scale_time
