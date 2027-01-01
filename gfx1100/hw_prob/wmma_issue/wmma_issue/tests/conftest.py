"""Opt-in checks requiring the original gfx1100 documents/toolchain.

These checks remain mandatory for a validated release (acceptance invokes
--run-environment-checks); local CPU regressions do not pretend to verify them.
"""
import pytest


def pytest_addoption(parser):
    parser.addoption('--run-environment-checks', action='store_true', default=False,
                     help='include external-source and original-toolchain expectations')


def pytest_configure(config):
    config.addinivalue_line('markers', 'external_source: requires original non-distributed manuals')
    config.addinivalue_line('markers', 'toolchain_expectation: requires original gfx1100 assembler behavior')


def pytest_collection_modifyitems(config, items):
    if config.getoption('--run-environment-checks'):
        return
    skip = pytest.mark.skip(reason='external source/toolchain check; enable --run-environment-checks (required for release)')
    for item in items:
        if item.get_closest_marker('external_source') or item.get_closest_marker('toolchain_expectation'):
            item.add_marker(skip)
