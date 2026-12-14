import codecs
import re
import shlex
import time
from typing import List, Optional

import paramiko
from paramiko.client import SSHClient
from paramiko.sftp_client import SFTPClient

from config.host.objects.host_configuration import HostConfiguration
from framework.exceptions.keyword_exception import KeywordException
from framework.logging.automation_logger import get_logger
from framework.ssh.prompt_response import PromptResponse
from framework.threading.thread_manager import ThreadManager


class SSHConnection:
    """
    This class holds information and actions for an ssh connection.
    """

    # Marker used to capture the remote command's real exit status on the
    # interactive prompt path. After the expected prompts have matched, the
    # shell is back at its prompt, so `echo $?` reports the exit status of the
    # command that was just run. The value is wrapped in a unique marker so it
    # can be recovered from the surrounding console noise (echoed command,
    # prompt, ANSI, etc.). See _capture_interactive_return_code.
    _RC_MARKER = "__ACE_RC__"
    _RC_PATTERN = re.compile(r"__ACE_RC__(\d{1,3})__ACE_RC__")

    def __init__(
        self,
        name: str,
        host: str,
        user: str,
        password: str,
        timeout: int = 30,
        ssh_port: int = 22,
        jump_host: HostConfiguration = None,
        proxy_command: str = None,
    ):
        """
        Initialize the SSH connection object.

        This sets up the basic configuration used to create an SSH session, optionally through a jump host
        or via a ProxyCommand.

        Args:
            name (str): The name of the connection.
            host (str): The target host to connect to.
            user (str): The SSH username.
            password (str): The SSH password.
            timeout (int): The timeout for establishing a connection, in seconds.
            ssh_port (int): The port used for SSH. Defaults to 22.
            jump_host (HostConfiguration, optional): Configuration for a jump host, if needed.
            proxy_command (str, optional): A ProxyCommand string for connecting through a proxy.
        """
        self.client = SSHClient()
        self.jump_host_client: Optional[SSHClient] = None
        self.name = name
        self.host = host
        self.user = user
        self.password = password
        self.timeout = timeout
        self.ssh_port = ssh_port
        self.jump_host = jump_host
        self.proxy_command = proxy_command
        self.is_connected = False

        self.last_return_code: Optional[int] = None  # The last Return Code

        # these are values are used for commands that require ssh pass on remote nodes
        self.use_ssh_pass = False
        self.ssh_pass_host = None
        self.ssh_pass_username = None
        self.ssh_pass_password = None
        self.output_start_line = -1  # for parsing out lines that come by default when using ssh pass

    def _connect_to_jump_host(self, allow_agent: bool = True, look_for_keys: bool = True, retries: int = 3, retry_delay: int = 5) -> SSHClient:
        """
        Connect to the configured jump host using SSH.

        Uses paramiko to establish the SSH session with the jump host, based on
        credentials provided in the `jump_host` configuration. Retries on transient
        failures such as 'Error reading SSH protocol banner'.

        Args:
            allow_agent (bool): Connect to SSH agent (Paramiko arg). Default is True.
            look_for_keys (bool): Re-use saved private keys (Paramiko arg). Default is True.
            retries (int): Number of connection attempts before giving up. Default is 3.
            retry_delay (int): Seconds to wait between attempts. Default is 5.

        Returns:
            SSHClient: The connected jump host SSH client.
        """
        host = self.jump_host.get_host()
        user_name = self.jump_host.get_credentials().get_user_name()
        password = self.jump_host.get_credentials().get_password()
        jump_host_ssh_port = self.jump_host.get_ssh_port()

        last_exception = None
        for attempt in range(1, retries + 1):
            jump_client = SSHClient()
            jump_client.set_missing_host_key_policy(paramiko.AutoAddPolicy)
            try:
                jump_client.connect(
                    host,
                    username=user_name,
                    password=password,
                    timeout=self.timeout,
                    allow_agent=allow_agent,
                    look_for_keys=look_for_keys,
                    port=jump_host_ssh_port,
                )
                return jump_client
            except BaseException as exception:
                jump_client.close()
                last_exception = exception
                get_logger().log_error(f"Failed to Connect to Jump-Host {host} (attempt {attempt}/{retries}): {exception}")
                if attempt < retries:
                    get_logger().log_info(f"Retrying jump host connection in {retry_delay}s...")
                    time.sleep(retry_delay)

        get_logger().log_error(f"Could not connect to gateway {host}:{jump_host_ssh_port} : {last_exception}")
        raise BaseException("Failed to connect to Jump-Host")

    def connect(self, allow_agent: bool = True, look_for_keys: bool = False) -> bool:
        """
        Create an SSH connection to the target host.

        Args:
            allow_agent (bool): Use SSH agent forwarding (Paramiko arg). Default is True.
            look_for_keys (bool): Search for saved private keys (Paramiko arg). Default is False.

        Returns:
            bool: True if the connection was successful, False otherwise.
        """
        is_connection_success = True
        self.client.set_missing_host_key_policy(paramiko.AutoAddPolicy)
        # AutoAddPolicy is only consulted for hosts without a cached key. When two controllers share one
        # address, a failover presents a different key, and paramiko would raise BadHostKeyException
        # before the policy runs. Clearing the cache lets the policy accept the current key.
        self.client.get_host_keys().clear()
        sock = None
        try:
            if self.proxy_command:
                sock = paramiko.ProxyCommand(self.proxy_command)
            elif self.jump_host:
                self._close_jump_host()
                self.jump_host_client = self._connect_to_jump_host(allow_agent, look_for_keys)
                sock = self.jump_host_client.get_transport().open_channel("direct-tcpip", (self.host, self.ssh_port), ("", 0), timeout=self.timeout)

            self.client.connect(
                self.host,
                username=self.user,
                password=self.password,
                timeout=self.timeout,
                allow_agent=allow_agent,
                look_for_keys=look_for_keys,
                port=self.ssh_port,
                sock=sock,
            )
            self.is_connected = True
        except BaseException as exception:
            get_logger().log_error(f"Failed to Connect to host {self.host} with username/password =" f" {self.user}/{self.password} with timeout {self.timeout}s")
            get_logger().log_error(f"Exception: {exception}")
            is_connection_success = False
            self._close_jump_host()
            self.client = SSHClient()
            self.is_connected = False

        return is_connection_success

    def send(self, cmd: str, command_timeout: int = None, reconnect_timeout: int = None, get_pty: bool = False) -> str:
        """
        Send a command to the SSH session and return the output.

        Retries the connection for up to `reconnect_timeout` seconds
        if the session is lost.

        Args:
            cmd (str): The command to execute.
            command_timeout (int): Optional timeout in seconds for a single command execution.
            reconnect_timeout (int): Time in seconds to retry the connection.
            get_pty (bool): Defaults to False. Whether to request a terminal when running a 'send' command.

        Returns:
            str: The output of the command.
        """
        return self._execute_command("SEND", cmd, command_timeout=command_timeout, reconnect_timeout=reconnect_timeout, get_pty=get_pty)

    def send_as_sudo(self, cmd: str, command_timeout: int = None, reconnect_timeout: int = None) -> str:
        """
        Sends a command using sudo and returns the output. Waits for reconnect timeout.

        Args:
            cmd (str): The command to send.
            command_timeout (int): Optional timeout in seconds for a single command execution.
            reconnect_timeout (int): How long to wait for SSH reconnection if needed.

        Returns:
            str: Output of the executed command.
        """
        return self._execute_command("SEND_SUDO", cmd, command_timeout=command_timeout, reconnect_timeout=reconnect_timeout)

    def send_as_sudo_non_interactive(self, cmd: str, command_timeout: int = None, reconnect_timeout: int = None) -> str:
        """
        Send a command with sudo privileges using a non-interactive channel.

        Unlike ``send_as_sudo``, which drives an interactive PTY and matches
        the ``@`` character as a command-complete marker (problematic when ``@``
        appears in the shell prompt, e.g. ``sysadmin@controller-0``), this method
        feeds the sudo password via stdin and executes through the non-interactive
        ``exec_command`` path.  This avoids premature prompt matching and echoed
        command corruption from fixed-width PTY line wrapping.

        The password is shell-quoted with ``shlex.quote()`` to prevent injection
        when it contains special characters.  Sudo's own password prompt is sent
        to stderr, which is discarded so it does not appear in the returned output.

        Args:
            cmd (str): The command to execute with sudo (without the ``sudo`` prefix).
                Same convention as ``send_as_sudo`` — the ``sudo`` wrapper is
                added automatically.
            command_timeout (int): Optional timeout in seconds for command execution.
            reconnect_timeout (int): Time in seconds to retry the connection if lost.

        Returns:
            str: The command output as a list of lines (consistent with ``send``
            and ``send_as_sudo``).
        """
        password = shlex.quote(self.password)
        wrapped_cmd = f"echo {password} | sudo -S {cmd} 2>/dev/null"
        output = self.send(wrapped_cmd, command_timeout=command_timeout, reconnect_timeout=reconnect_timeout)

        return output

    def send_expect_prompts(self, cmd: str, prompts: List[PromptResponse], command_timeout: int = None, reconnect_timeout: int = None) -> str:
        """
        Sends a command, waits for prompts and returns the output.

        Waits for the reconnect timeout in case of SSH disconnects.

        Args:
            cmd (str): The command to send.
            prompts (List[PromptResponse]): The prompts to expect.
            command_timeout (int): Optional timeout in seconds for a single command execution.
            reconnect_timeout (int): The amount of time in seconds to wait for SSH connection.

        Returns:
            str: The output of the command.
        """
        return self._execute_command("SEND_EXPECT_PROMPTS", cmd, command_timeout=command_timeout, reconnect_timeout=reconnect_timeout, prompts=prompts)

    def _execute_command(
        self,
        action: str,
        cmd: str,
        command_timeout: int = None,
        reconnect_timeout: int = None,
        prompts: List[PromptResponse] = None,
        get_pty: bool = False,
    ) -> str:
        """
        Executes the given action with the given command.

        Waits for reconnect timeout in case of SSH disconnects.

        Args:
            action (str): The action to execute, e.g., SEND, SEND_SUDO, SEND_EXPECT_PROMPTS.
            cmd (str): The command to run.
            command_timeout (int): Timeout in seconds for a single command execution.
            reconnect_timeout (int): The time in seconds to wait for SSH connection.
            prompts (List[PromptResponse], optional): Expected prompts, if any.
            get_pty (bool): Defaults to False. Whether to request a terminal when running a 'send' command.

        Returns:
            str: The output of the command.
        """
        if not command_timeout:
            command_timeout = 60
        if not reconnect_timeout:
            reconnect_timeout = 600

        timeout = time.time() + reconnect_timeout
        refresh_timeout = 5

        # if we are using ssh pass, we need to wrap the call
        if self.use_ssh_pass:
            if action == "SEND_SUDO":  # if it a sudo call we need further changes to avoid password prompt
                cmd = f'{self.get_ssh_pass_str()} "echo "{self.ssh_pass_password}" | sudo -S {cmd}"'
                # since we do not need prompts or to prepend sudo now, change Action to just 'SEND'
                action = "SEND"
            else:
                # Quote the command for the controller's shell, so single quotes in it reach the target host intact.
                cmd = f"{self.get_ssh_pass_str()} {shlex.quote(cmd)}"

        while time.time() < timeout:
            try:

                if not self.is_connected:
                    self.connect()

                thread_manager = ThreadManager(timeout=command_timeout)

                if action == "SEND":
                    thread_manager.start_thread("SSH_Command", self._send, cmd, get_pty=get_pty)
                elif action == "SEND_SUDO":
                    thread_manager.start_thread("SSH_Command", self._send_as_sudo, cmd, command_timeout=command_timeout)
                elif action == "SEND_EXPECT_PROMPTS":
                    thread_manager.start_thread("SSH_Command", self._send_expect_prompts, cmd, prompts, timeout=command_timeout)
                else:
                    raise ValueError(f"{action} is not a supported command for an SSHConnection.")

                thread_manager.join_all_threads()
                output = thread_manager.get_thread_object("SSH_Command").get_result()

                # if we use ssh pass we want to skip the preamble before sending back ouput
                if self.use_ssh_pass and self.output_start_line != -1:  # if -1 it's the call to get preamble so return whole output
                    output = output[self.output_start_line :]
                return output

            except Exception as e:
                get_logger().log_info(f"SSH command failed to execute. Reconnecting and trying again in {refresh_timeout} seconds. " f"Exception: {str(e)}")
                time.sleep(refresh_timeout)
                self.is_connected = False

    def _send(self, cmd: str, timeout: int = 30, get_pty: bool = False) -> str:
        """
        Sends the given command with the specified timeout.

        Args:
            cmd (str): The command to send.
            timeout (int): The timeout in seconds for command execution.
            get_pty (bool): Defaults to False. Whether to request a terminal when running a 'send' command.

        Returns:
            str: The output of the command.
        """
        get_logger().log_ssh(cmd)

        stdin, stdout, stderr = self.client.exec_command(cmd, timeout=timeout, get_pty=get_pty)
        stdout.channel.set_combine_stderr(True)
        self.last_return_code = stdout.channel.recv_exit_status()
        output = stdout.readlines()

        for line in output:
            clean_line = line.rstrip("\n")
            get_logger().log_ssh(clean_line)

        return output

    def _send_as_sudo(self, cmd: str, command_timeout: int = None) -> str:
        """
        Sends the specified command using sudo and handles the password prompt.

        Args:
            cmd (str): The command to execute with sudo.
            command_timeout (int): Optional timeout in seconds for the command execution. Defaults to None, which uses the default timeout.

        Returns:
            str: The output of the command.
        """
        # Deliberately skipping the "P" in the password as some prompts have
        # different cases
        sudo_password_prompt = PromptResponse("assword", self.password)
        sudo_completed = PromptResponse("@")
        sudo_prompts = [sudo_password_prompt, sudo_completed]
        return self.send_expect_prompts("sudo {}".format(cmd), sudo_prompts, command_timeout=command_timeout)

    def _send_expect_prompts(self, cmd: str, prompts: List[PromptResponse], timeout: int = 30) -> str:
        """
        Send the command and wait for the specified prompts in order.

        Args:
            cmd (str): The command to execute.
            prompts (List[PromptResponse]): An ordered list of prompts we expect and
                the associated responses.
            timeout (int): Timeout in seconds to wait for each prompt.

        Returns:
            str: The SSH output generated before the last prompt. If there are
            intermediate prompts, returns the output between the last two prompts.
        """
        if not prompts or len(prompts) < 1:
            raise ValueError("You must specify a list with at least one prompt to call this " "function. Otherwise, please call 'send' instead.")

        code = -1

        # Open up a channel to control the SSH connection and send the command.
        channel = self.client.invoke_shell()
        self.__send_in_channel(channel, cmd)

        # Keep going until we have matched every prompt in order
        # Or we timeout from receiving output from the ssh connection
        for prompt in prompts:
            is_prompt_match = False
            output_since_last_prompt = ""

            while not is_prompt_match:
                # Read the response from the server.
                code, output_buffer = self.__read_from_channel(channel, timeout)

                if code != 0:
                    get_logger().log_warning(f"Failed to match prompt of {prompt.get_prompt_substring()}")
                    break

                # Log the current console output.
                get_logger().log_info(output_buffer.rstrip())

                # Add the currently read buffer to the output
                output_since_last_prompt += output_buffer
                prompt.set_complete_output(output_since_last_prompt)
                is_prompt_match = prompt.get_prompt_substring() in output_since_last_prompt

                # If we match the prompt, send the associated response if any.
                if is_prompt_match and prompt.get_prompt_response():
                    self.__send_in_channel(channel, prompt.get_prompt_response())

        if code == 0:
            self.last_return_code = self._capture_interactive_return_code(channel, timeout)
        else:
            self.last_return_code = code

        complete_output = prompts[-1].get_complete_output()

        # output is a long string, break into list using line breaks but add back the line break as it's needed
        # for table parsing
        output_list = [line + "\n" for line in complete_output.split("\n") if line]

        return output_list

    def _capture_interactive_return_code(self, channel: paramiko.Channel, timeout: int) -> Optional[int]:
        """
        Read the exit status of the last command run on an interactive channel.

        After the expected prompts have matched, the interactive shell is back
        at its prompt, so running ``echo <marker>$?<marker>`` reports the exit
        status of the command that just finished. The value is wrapped in a
        unique marker so it can be recovered from surrounding console noise (the
        echoed command, the shell prompt, ANSI sequences, etc.). The ``echo``
        command string itself also contains the literal marker, so the LAST
        match in the output is taken: that is the command's output line, not the
        echoed command.

        This is what makes ``get_return_code()`` report the remote command's
        real exit status on the interactive path rather than the channel-read
        status.

        Args:
            channel (paramiko.Channel): The interactive shell channel the
                command was run on, already back at a shell prompt.
            timeout (int): Per-read timeout in seconds, matching the prompt loop.

        Returns:
            Optional[int]: The remote command's exit status, or ``None`` if it
            could not be read back (e.g. the probe timed out or produced no
            parseable marker).
        """
        probe = f"echo {self._RC_MARKER}$?{self._RC_MARKER}"
        self.__send_in_channel(channel, probe)

        # Accumulate reads until the value-bearing marker pair appears or we run
        # out of time. The echoed command shows the marker with the literal
        # "$?" between the markers; the real value line shows digits, so we only
        # accept a match whose middle group is numeric (the regex enforces \d).
        collected = ""
        deadline = time.time() + timeout
        while time.time() < deadline:
            code, buffer = self.__read_from_channel(channel, timeout)
            if code != 0:
                break
            collected += buffer
            matches = self._RC_PATTERN.findall(collected)
            if matches:
                return int(matches[-1])

        get_logger().log_warning("Could not read back the interactive command's exit status; returning None.")
        return None

    def __send_in_channel(self, ssh_channel: paramiko.Channel, cmd: str) -> None:
        """
        Send a command through the given SSH channel.

        This method assumes the channel was opened via `invoke_shell()` and waits
        until the channel is ready before sending the command.

        Args:
            ssh_channel (paramiko.Channel): The SSH channel obtained from
                `self.client.invoke_shell()`.
            cmd (str): The command to send.
        """
        while not ssh_channel.send_ready():
            time.sleep(0.009)  # Avoid spamming the channel. Value taken from paramiko-expect.
        get_logger().log_info(f"Sending command: {cmd}")
        ssh_channel.send(cmd)
        ssh_channel.send("\n")

    def __read_from_channel(self, ssh_channel: paramiko.Channel, timeout: int) -> tuple[int, str]:
        """
        Read data from an SSH channel opened via `invoke_shell()`.

        Waits for the channel to be ready and reads the output. Times out if no
        response is received in the given number of seconds.

        Args:
            ssh_channel (paramiko.Channel): The SSH channel obtained from
                `self.client.invoke_shell()`.
            timeout (int): Time in seconds to wait for a response.

        Returns:
            tuple[int, str]: A tuple of return code and string output.
                - Return code: 0 on success, -1 on timeout or connection closed.
                - Output: The response string read from the SSH channel.
        """
        # Setup Variables
        decoder = codecs.getincrementaldecoder("utf-8")()
        base_time = time.time()

        # Avoids paramiko hang when recv is not ready yet
        while not ssh_channel.recv_ready():
            time.sleep(0.009)  # Avoid spamming the channel. Value taken from paramiko-expect.
            if time.time() >= (base_time + timeout):
                get_logger().log_warning("SSH output read timed out — buffer may be incomplete or prompt unmatched.")
                return -1, "Timeout Exceeded"

        # Read some of the output - increased buffer size for large outputs
        current_buffer = ssh_channel.recv(8192)

        # If we have an empty buffer, then the SSH session has been closed
        if len(current_buffer) == 0:
            get_logger().log_warning("SSH session closed: received empty buffer from remote channel")
            return -1, "Connection has been closed"

        # Convert the buffer to our chosen encoding
        current_buffer_decoded = decoder.decode(current_buffer)

        # Strip ANSI escape sequences added by shell commands like sudo or colored prompts
        # These sequences are common in interactive `invoke_shell()` sessions
        current_buffer_decoded = self._strip_ansi_sequences(current_buffer_decoded)

        # Strip all ugly \r (Ctrl-M making) characters from the current read
        current_buffer_decoded = current_buffer_decoded.replace("\r", "")

        return 0, current_buffer_decoded

    def is_reachable(self) -> bool:
        """
        Test whether an SSH connection to the target host can be established.

        Attempts to establish the connection if it is not already connected.
        Unlike reading connection state directly, this actively verifies that
        the host accepts the SSH session, so callers can decide whether to
        proceed against the target or treat it as unreachable.

        Returns:
            bool: True if the connection is established (or was already
            established), False if the connection attempt failed.
        """
        if self.is_connected:
            return True
        return self.connect()

    def get_return_code(self) -> Optional[int]:
        """
        Return the last return code captured by this SSH connection.

        This is the remote command's real exit status on both paths:
        - Non-interactive (``send`` / ``send_as_sudo_non_interactive``): taken
          from ``recv_exit_status()``.
        - Interactive (``send_as_sudo`` / ``send_expect_prompts``): read back
          from the shell with ``echo $?`` once the expected prompts matched.
          Returns ``None`` only if that value could not be read
          back (e.g. the probe timed out), and ``-1`` if the prompt read itself
          failed (timeout / closed channel).

        Returns:
            Optional[int]: The last return code from the most recent SSH command.
        """
        return self.last_return_code

    def _close_jump_host(self) -> None:
        """Close the jump host SSH client if it exists."""
        if self.jump_host_client:
            try:
                self.jump_host_client.close()
            except Exception:
                pass
            self.jump_host_client = None

    def close(self) -> None:
        """
        Close the SSH connection and the jump host connection if any.

        This shuts down the underlying Paramiko SSH client(s).

        Returns:
            None:
        """
        self.client.close()
        self._close_jump_host()

    def set_name(self, name: str) -> None:
        """
        Sets the name of this SSH connection

        Args:
            name (str): Name to assign to this SSH connection

        """
        self.name = name

    def get_name(self) -> str:
        """
        Get the name of this SSH connection.

        Returns:
            str: The name of the connection.
        """
        return self.name

    def get_sftp_client(self, reconnect_timeout: int = 600) -> SFTPClient:
        """
        Get an SFTP client for file operations.

        Retries the connection for up to `reconnect_timeout` seconds if disconnected.
        If no SFTP client can be obtained in that time, an exception is raised
        instead of returning None, so callers get a clear connection error rather
        than a later AttributeError on a None client.

        Args:
            reconnect_timeout (int): The number of seconds to retry connecting.

        Returns:
            SFTPClient: A Paramiko SFTP client for performing file operations.

        Raises:
            KeywordException: If an SFTP client could not be obtained within `reconnect_timeout` seconds.
        """
        timeout = time.time() + reconnect_timeout
        refresh_timeout = 5

        last_error: Optional[Exception] = None
        while time.time() < timeout:
            try:
                # connect() reports failure through its return value rather than raising, so
                # check it here instead of calling open_sftp() on an unconnected client.
                if not self.is_connected and not self.connect():
                    raise KeywordException(f"Could not establish an SSH connection to {self.host}:{self.ssh_port} as {self.user}.")
                sftp_client = self.client.open_sftp()
                if sftp_client:
                    return sftp_client
                raise KeywordException("The SSH client returned no SFTP client.")  # caught below, which reconnects and retries
            except Exception as e:
                last_error = e
                get_logger().log_info(f"Failed to get sftp client. Reconnecting and trying again in {refresh_timeout} seconds. " f"Exception: {str(e)}")
                time.sleep(refresh_timeout)
                self.is_connected = False

        raise KeywordException(f"Unable to get an SFTP client for {self.host}:{self.ssh_port} within {reconnect_timeout} seconds. Last error: {last_error}")

    def setup_ssh_pass(self, host_name: str, host_user_name: str, host_password: str) -> None:
        """
        Set up the connection to use sshpass for remote authentication.

        Stores SSH credentials and calculates the starting line number to strip
        connection preamble in subsequent SSH commands.

        Args:
            host_name (str): The host to use sshpass on.
            host_user_name (str): The username for SSH authentication.
            host_password (str): The password for SSH authentication.
        """
        # setup this ssh connection with ssh pass parameters
        self.use_ssh_pass = True
        self.ssh_pass_host = host_name
        self.ssh_pass_username = host_user_name
        self.ssh_pass_password = host_password

        # get preamble so we can parse it out
        output = self.send("\n")
        self.output_start_line = len(output)

    def get_ssh_pass_str(self) -> str:
        """
        Return the SSH pass command string.

        This wraps SSH calls with `sshpass` to support automated password-based login.

        Returns:
            str: The formatted SSH pass command string.
        """
        return f"sshpass -p '{self.ssh_pass_password}' ssh -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null {self.ssh_pass_username}@{self.ssh_pass_host}"

    def __str__(self) -> str:
        """
        Return the string representation of this connection.

        Returns:
            str: A string identifying this SSH connection.
        """
        return f"ssh_con:{self.name}"

    @staticmethod
    def _strip_ansi_sequences(text: str) -> str:
        """
        Remove ANSI escape sequences from a string.

        This is a commonly used regular expression for matching ANSI terminal
        control codes (e.g., color codes, cursor movement, etc.). These are
        typically found in output from interactive shell commands.

        Regex pattern adapted from:
        - https://stackoverflow.com/a/14693789
        - https://github.com/chalk/ansi-regex/blob/main/index.js

        Args:
            text (str): A string that may contain ANSI escape sequences.

        Returns:
            str: Cleaned string without ANSI sequences.
        """
        ansi_escape_pattern = re.compile(r"\x1B(?:[@-Z\\-_]|\[[0-?]*[ -/]*[@-~])")
        return ansi_escape_pattern.sub("", text)
