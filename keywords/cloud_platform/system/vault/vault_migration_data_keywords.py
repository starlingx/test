import base64
import json
from typing import Any, Callable

from framework.exceptions.keyword_exception import KeywordException
from framework.ssh.ssh_connection import SSHConnection
from keywords.base_keyword import BaseKeyword
from keywords.cloud_platform.system.openbao.openbao_keywords import OpenBaoKeywords
from keywords.cloud_platform.system.vault.objects.vault_migration_data_object import VaultMigrationDataObject
from keywords.cloud_platform.system.vault.objects.vault_migration_seed_object import VaultMigrationSeedObject
from keywords.cloud_platform.system.vault.vault_keywords import VaultKeywords
from keywords.k8s.k8s_base_keyword import K8sBaseKeyword
from keywords.k8s.pods.kubectl_exec_in_pods_keywords import KubectlExecInPodsKeywords


class VaultMigrationDataKeywords(BaseKeyword):
    """Keywords to store known data in Vault and read it back from Vault or from the migrated OpenBao.

    The root token is piped from its Kubernetes secret into the server pod, so it never
    appears on a command line or in the log.
    """

    KV_MOUNT = "secret"
    AUTH_METHOD = "kubernetes"
    POLICY_FILE = "/tmp/migration-seed-policy.hcl"

    def __init__(self, ssh_connection: SSHConnection):
        """Initialize the data keywords.

        Args:
            ssh_connection (SSHConnection): SSH connection to the active controller.
        """
        self.ssh_connection = ssh_connection
        self.k8s = K8sBaseKeyword(ssh_connection)
        self.kubectl_exec = KubectlExecInPodsKeywords(ssh_connection)
        self.openbao = OpenBaoKeywords(ssh_connection)

    def seed_vault(self, seed: VaultMigrationSeedObject) -> None:
        """Store the seed data in Vault: a KV v2 mount with secrets, a policy, and a Kubernetes auth config and role.

        Args:
            seed (VaultMigrationSeedObject): The data to store.
        """
        pod = f"{VaultKeywords.SERVER_STATEFULSET}-0"
        encoded_policy = base64.b64encode(seed.get_policy_body().encode()).decode()
        self.kubectl_exec.run_pod_exec_cmd(pod, f"sh -c 'echo {encoded_policy} | base64 -d > {self.POLICY_FILE}'", options=f"-n {VaultKeywords.NAMESPACE}")
        steps = seed.get_seed_commands("vault", self.KV_MOUNT, self.AUTH_METHOD, self.POLICY_FILE)
        self._run_in_pod(VaultKeywords.NAMESPACE, pod, self._vault_token_command(), "VAULT_TOKEN", "", " && ".join(steps), keep_stderr=True)

    def read_vault_data(self, seed: VaultMigrationSeedObject) -> VaultMigrationDataObject:
        """Read the seeded data from Vault.

        Args:
            seed (VaultMigrationSeedObject): The seed that says which secrets, policy and role to read.

        Returns:
            VaultMigrationDataObject: What Vault holds.
        """
        pod = f"{VaultKeywords.SERVER_STATEFULSET}-0"

        def run(script: str) -> str:
            return self._run_in_pod(VaultKeywords.NAMESPACE, pod, self._vault_token_command(), "VAULT_TOKEN", "", script)

        return self._read_data("vault", run, seed)

    def read_openbao_data(self, seed: VaultMigrationSeedObject) -> VaultMigrationDataObject:
        """Read the seeded data from the migrated OpenBao.

        Args:
            seed (VaultMigrationSeedObject): The seed that says which secrets, policy and role to read.

        Returns:
            VaultMigrationDataObject: What OpenBao holds.

        Raises:
            KeywordException: If no OpenBao server pod is active.
        """
        pod = self._get_active_openbao_pod()

        def run(script: str) -> str:
            return self._run_in_pod(OpenBaoKeywords.NAMESPACE, pod, self._openbao_token_command(), "BAO_TOKEN", self._openbao_env(), script)

        return self._read_data("bao", run, seed)

    def get_openbao_raft_voters(self) -> dict[str, str]:
        """Get the OpenBao raft voters and their state.

        Returns:
            dict[str, str]: Pod name to "leader" or "follower", for every voter.

        Raises:
            KeywordException: If no OpenBao server pod is active.
        """
        pod = self._get_active_openbao_pod()
        output = self._run_in_pod(OpenBaoKeywords.NAMESPACE, pod, self._openbao_token_command(), "BAO_TOKEN", self._openbao_env(), "bao operator raft list-peers -format=json")
        servers = self._parse_json(output).get("data", {}).get("config", {}).get("servers", [])
        return {server["address"].split(".", 1)[0]: ("leader" if server.get("leader") else "follower") for server in servers if server.get("voter")}

    def _read_data(self, cli: str, run: Callable[[str], str], seed: VaultMigrationSeedObject) -> VaultMigrationDataObject:
        """Read mounts, policies, auth methods, the seeded secrets, policy, role and auth config with a store's CLI.

        Args:
            cli (str): The CLI name, "vault" or "bao".
            run (Callable[[str], str]): Runs a script in the store's server pod and returns its output.
            seed (VaultMigrationSeedObject): The seed that says what to read.

        Returns:
            VaultMigrationDataObject: What the store holds.
        """
        mounts = list(self._parse_json(run(f"{cli} secrets list -format=json")).keys())
        policies = self._parse_json(run(f"{cli} policy list -format=json"))
        auth_methods = list(self._parse_json(run(f"{cli} auth list -format=json")).keys())
        policy_body = run(f"{cli} policy read {seed.get_policy_name()}")
        secrets = {path: self._parse_json(run(f"{cli} kv get -format=json {self.KV_MOUNT}/{path}"))["data"]["data"] for path in seed.get_secrets()}
        role_data = self._parse_json(run(f"{cli} read -format=json auth/{self.AUTH_METHOD}/role/{seed.get_role_name()}"))["data"]
        role = {key: sorted(role_data[key]) for key in ("bound_service_account_names", "bound_service_account_namespaces", "policies")}
        kubernetes_host = self._parse_json(run(f"{cli} read -format=json auth/{self.AUTH_METHOD}/config"))["data"]["kubernetes_host"]
        return VaultMigrationDataObject(mounts, policies, auth_methods, policy_body, secrets, role, kubernetes_host)

    def _run_in_pod(self, namespace: str, pod: str, token_command: str, token_env: str, extra_env: str, script: str, keep_stderr: bool = False) -> str:
        """Run a CLI script in a server pod with the root token piped in over stdin.

        Args:
            namespace (str): The pod namespace.
            pod (str): The server pod name.
            token_command (str): Shell command that prints the root token.
            token_env (str): The environment variable the CLI reads the token from.
            extra_env (str): Further environment assignments for the CLI, may be empty.
            script (str): The script to run; it must not contain single quotes.
            keep_stderr (bool): Whether to keep the standard error of the exec in the output.

        Returns:
            str: The standard output of the script.
        """
        stderr = "" if keep_stderr else " 2>/dev/null"
        inner = f"read T; export {token_env}=$T HOME=/tmp {extra_env}; {script}"
        command = f"{token_command} | kubectl exec -i -n {namespace} {pod} -- sh -c '{inner}'{stderr}"
        output = self.ssh_connection.send(self.k8s.k8s_config.export(command))
        self.validate_success_return_code(self.ssh_connection)
        return "\n".join(output) if isinstance(output, list) else str(output)

    def _vault_token_command(self) -> str:
        """Get the shell command that prints the Vault root token.

        Returns:
            str: The command.
        """
        return f"kubectl get secret cluster-key-root -n {VaultKeywords.NAMESPACE} -o jsonpath='{{.data.strdata}}' | base64 -d"

    def _openbao_token_command(self) -> str:
        """Get the shell command that prints the OpenBao root token from the current unseal generation.

        Returns:
            str: The command.
        """
        generation = self.openbao.get_current_gen_secret_name()
        extract = "import sys,json;print(json.load(sys.stdin)['root_token'])"
        return f"kubectl get secret {generation} -n {OpenBaoKeywords.NAMESPACE} -o jsonpath='{{.data.data}}' | base64 -d | python3 -c \"{extract}\""

    def _openbao_env(self) -> str:
        """Get the environment assignments the OpenBao CLI needs in the server pod.

        Returns:
            str: The assignments.
        """
        return f"BAO_ADDR={OpenBaoKeywords.POD_BAO_ADDR} BAO_CACERT={OpenBaoKeywords.POD_CA_CERT}"

    def _get_active_openbao_pod(self) -> str:
        """Get the active OpenBao server pod.

        Returns:
            str: The pod name.

        Raises:
            KeywordException: If no OpenBao server pod is active.
        """
        pod = self.openbao.get_active_server_pod_name()
        if not pod:
            raise KeywordException("No OpenBao server pod is labelled active")
        return pod

    @staticmethod
    def _parse_json(output: str) -> Any:
        """Parse the JSON in the output of a CLI command.

        Args:
            output (str): The command output.

        Returns:
            Any: The parsed JSON.

        Raises:
            KeywordException: If the output holds no JSON.
        """
        starts = [index for index in (output.find("{"), output.find("[")) if index >= 0]
        if not starts:
            raise KeywordException(f"No JSON in the command output: {output[:200]}")
        return json.loads(output[min(starts) :])
