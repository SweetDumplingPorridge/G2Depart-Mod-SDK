"""CLI wiring for isolated managed activation and read-only verification."""

from functools import partial
from pathlib import Path
import subprocess
import sys

from sdk.platform_sdk import SdkError

from .activation import activate_isolated, rollback_isolated, verify_isolated_activation
from .registry_cli import _emit


def _command(action, args):
    try:
        if action is rollback_isolated:
            result = action(args.isolated_root)
        else:
            result = action(args.package_paths, args.receipt, args.isolated_root)
    except SdkError as exc:
        _emit(sys.stderr, {'status': 'ERROR', 'error': exc.as_dict()})
        return 2
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
        _emit(sys.stderr, {'status': 'ERROR', 'error': {'code': 'ACTIVATION_ERROR', 'message': str(exc)}})
        return 2
    _emit(sys.stdout, result)
    return 0


def add_activation_parsers(subparsers):
    for name, action in (
        ('activate-isolated', activate_isolated),
        ('verify-isolated-activation', verify_isolated_activation),
        ('rollback-isolated', rollback_isolated),
    ):
        parser = subparsers.add_parser(name, help=action.__doc__)
        parser.add_argument('--isolated-root', type=Path, required=True)
        if action is not rollback_isolated:
            parser.add_argument('--receipt', type=Path, required=True)
            parser.add_argument('package_paths', nargs='+', type=Path, metavar='PACKAGE')
        parser.set_defaults(func=partial(_command, action))
