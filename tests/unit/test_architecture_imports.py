import os
import subprocess
import sys


def test_domain_import_does_not_load_persistence_libraries() -> None:
    environment = os.environ.copy()
    environment["PYTHONPATH"] = "src"
    subprocess.run(
        [
            sys.executable,
            "-c",
            "import sys; import techpulse.domain; "
            "assert 'sqlalchemy' not in sys.modules; "
            "assert 'pydantic_settings' not in sys.modules",
        ],
        check=True,
        env=environment,
    )


def test_layer_packages_are_importable() -> None:
    import techpulse.application
    import techpulse.infrastructure
    import techpulse.presentation

    assert techpulse.application.__doc__
    assert techpulse.infrastructure.__doc__
    assert techpulse.presentation.__doc__
