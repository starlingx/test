import inspect
from typing import Callable


class SecretArgumentMasker:
    """Hides the values of password-like keyword arguments before they are logged.

    This is not a keyword, so calling it from the keyword hook is not itself logged.
    """

    SECRET_ARGUMENT_MASK = "****"
    SECRET_ARGUMENT_NAME_SUFFIXES = ("password", "passwd", "passphrase", "syspass", "secret", "credentials")

    def is_secret_argument_name(self, argument_name: str) -> bool:
        """Tell whether an argument name looks like it holds a secret.

        Args:
            argument_name (str): Name of a keyword argument.

        Returns:
            bool: True if the name ends with password, passwd, passphrase, syspass, secret or credentials.
        """
        return argument_name.lower().endswith(self.SECRET_ARGUMENT_NAME_SUFFIXES)

    def mask_arguments(self, function: Callable, args: tuple, kwargs: dict) -> tuple:
        """Replace the values of password-like arguments so keyword logs never show them.

        Args:
            function (Callable): The keyword function being called.
            args (tuple): Positional arguments passed to the keyword.
            kwargs (dict): Keyword arguments passed to the keyword.

        Returns:
            tuple: The positional arguments and the keyword arguments, with secret values masked.
        """
        masked_kwargs = {key: self.SECRET_ARGUMENT_MASK if self.is_secret_argument_name(key) else value for key, value in kwargs.items()}
        try:
            parameter_names = list(inspect.signature(function).parameters)
        except (TypeError, ValueError):
            return args, masked_kwargs
        masked_args = tuple(self.SECRET_ARGUMENT_MASK if index < len(parameter_names) and self.is_secret_argument_name(parameter_names[index]) else value for index, value in enumerate(args))
        return masked_args, masked_kwargs
