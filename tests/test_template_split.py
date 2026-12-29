"""The template split is a frozen data contract (ADR 0007). Do not edit without Jon's OK."""

from collections import Counter

from invoice_processing.generator_v1 import TEMPLATE_CATALOG, build_v1_batch

FROZEN_SPLIT = {
    "clean-01": ("classic", "dev"),
    "clean-02": ("classic", "dev"),
    "clean-03": ("classic", "dev"),
    "clean-04": ("banded", "dev"),
    "clean-05": ("banded", "dev"),
    "clean-06": ("ledger", "heldout_template"),
    "clean-07": ("ledger", "heldout_template"),
    "clean-08": ("ledger", "heldout_template"),
    "typical-01": ("modern", "dev"),
    "typical-02": ("modern", "dev"),
    "typical-03": ("modern", "dev"),
    "typical-04": ("letterhead", "dev"),
    "typical-05": ("letterhead", "dev"),
    "typical-06": ("sidebar", "heldout_template"),
    "typical-07": ("sidebar", "heldout_template"),
    "typical-08": ("sidebar", "heldout_template"),
    "muddled-01": ("dense", "dev"),
    "muddled-02": ("dense", "dev"),
    "muddled-03": ("dense", "dev"),
    "muddled-04": ("statement", "dev"),
    "muddled-05": ("statement", "dev"),
    "muddled-06": ("statement", "dev"),
    "muddled-07": ("carbon", "heldout_template"),
    "muddled-08": ("carbon", "heldout_template"),
}


def test_template_ids_layouts_and_split_are_frozen() -> None:
    assert {t.id: (t.layout, t.split) for t in TEMPLATE_CATALOG} == FROZEN_SPLIT


def test_invoice_split_follows_template_split_with_a_test_slice_of_dev_templates() -> None:
    for composition in ("demo", "full"):
        invoices = build_v1_batch(seed=304, composition=composition)
        for invoice in invoices:
            layout_split = FROZEN_SPLIT[invoice["template_id"]][1]
            if layout_split == "heldout_template":
                assert invoice["split"] == "heldout_template"
            else:
                assert invoice["split"] in ("dev", "test")
        dev_template = Counter(
            invoice["split"] for invoice in invoices if invoice["split"] != "heldout_template"
        )
        share = dev_template["test"] / (dev_template["test"] + dev_template["dev"])
        assert 0.15 <= share <= 0.25
