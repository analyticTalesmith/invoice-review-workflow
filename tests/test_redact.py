"""Card and bank numbers are scrubbed before any text reaches a log, trace or review item."""

from invoice_processing.redact import scrub


def test_a_card_number_is_scrubbed() -> None:
    assert scrub("Paid with 4111 1111 1111 1111 today") == "Paid with [card number] today"
    assert scrub("card 4111-1111-1111-1111") == "card [card number]"


def test_a_long_number_that_fails_the_card_checksum_is_kept() -> None:
    assert scrub("Order 4111111111111112") == "Order 4111111111111112"


def test_bank_account_and_routing_numbers_are_scrubbed() -> None:
    assert scrub("Account no. 000123456789") == "Account no. [bank number]"
    assert (
        scrub("Routing: 021000021, acct 98765432") == "Routing: [bank number], acct [bank number]"
    )
    assert scrub("IBAN GB82 WEST 1234 5698 7654 32") == "IBAN [bank number]"


def test_invoice_details_are_kept() -> None:
    text = "Ninefold IT Support NF01114, EIN 00-5488175, total $1,183.79"
    assert scrub(text) == text
