"""Checks that the project is installed and that tests can import it."""

import explainer


def test_the_package_can_be_imported() -> None:
    assert explainer.__doc__
