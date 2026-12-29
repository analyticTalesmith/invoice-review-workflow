from invoice_processing.bootstrap import main


def test_composition_root_is_the_example_entrypoint() -> None:
    assert callable(main)
