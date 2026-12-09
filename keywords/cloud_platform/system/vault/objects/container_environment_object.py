import json
from typing import Union


class ContainerEnvironmentObject:
    """The environment variables of the containers of one workload, as printed by kubectl."""

    def __init__(self, command_output: Union[str, list[str]]):
        """Initialize the environment from the JSON that kubectl prints for the ``env`` fields of the containers.

        Args:
            command_output (Union[str, list[str]]): The kubectl output. It may be empty, and each container
                that has environment variables adds one JSON list.
        """
        raw = "".join(command_output) if isinstance(command_output, list) else command_output
        self.values: dict[str, str] = {}
        decoder = json.JSONDecoder()
        position = raw.find("[")
        while 0 <= position < len(raw):
            try:
                variables, end = decoder.raw_decode(raw, position)
            except ValueError:
                break
            for variable in variables if isinstance(variables, list) else []:
                if isinstance(variable, dict) and "name" in variable:
                    self.values.setdefault(variable["name"], variable.get("value", ""))
            position = raw.find("[", end)

    def get_value(self, name: str) -> str:
        """Get the value of an environment variable.

        Args:
            name (str): The variable name.

        Returns:
            str: The value, or an empty string if no container sets the variable.
        """
        return self.values.get(name, "")
