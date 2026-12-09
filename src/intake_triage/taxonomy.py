"""Triage taxonomy: queues a small support team routes intake messages to, plus urgency.

The offline proxy dataset is Banking77 (PolyAI, CC-BY-4.0): 13,083 real-world style customer
messages to a digital bank, each labelled with one of 77 fine-grained intents. A triage desk does
not route to 77 intents; it routes to a handful of queues and pulls urgent items forward. The
mapping below collapses intents into 8 queues and flags 9 intents as urgent (money or account at
risk right now). The mapping is this project's design choice, documented in
docs/adr/0002-proxy-dataset-and-queue-mapping.md, and it is the thing a real pilot would replace
with the customer's own queue list during discovery.
"""
from __future__ import annotations

QUEUES: dict[str, str] = {
    "cards": "Ordering, delivering, activating and using physical/virtual cards, PINs, wallets",
    "card_payments": "Pending, declined, reverted, duplicated or disputed card payments and refunds",
    "transfers": "Bank transfers in/out, beneficiaries, transfer status and timing",
    "top_up": "Adding money to the account: top-up methods, limits, failures, reversals",
    "cash_atm": "ATM withdrawals: declined, pending, wrong amount, fees",
    "fx_fees": "Exchange rates, currency support, and fees charged",
    "account_identity": "Identity verification, personal details, passcode, eligibility, closing the account",
    "fraud_security": "Lost/stolen/compromised cards or phones and transactions the customer does not recognise",
}

INTENT_TO_QUEUE: dict[str, str] = {
    # cards
    "activate_my_card": "cards", "apple_pay_or_google_pay": "cards", "card_about_to_expire": "cards",
    "card_acceptance": "cards", "card_arrival": "cards", "card_delivery_estimate": "cards",
    "card_linking": "cards", "card_not_working": "cards", "change_pin": "cards",
    "contactless_not_working": "cards", "disposable_card_limits": "cards",
    "get_disposable_virtual_card": "cards", "get_physical_card": "cards", "getting_spare_card": "cards",
    "getting_virtual_card": "cards", "order_physical_card": "cards", "pin_blocked": "cards",
    "virtual_card_not_working": "cards", "visa_or_mastercard": "cards", "card_swallowed": "cards",
    # card payments
    "declined_card_payment": "card_payments", "pending_card_payment": "card_payments",
    "reverted_card_payment?": "card_payments", "Refund_not_showing_up": "card_payments",
    "request_refund": "card_payments", "transaction_charged_twice": "card_payments",
    "card_payment_wrong_exchange_rate": "card_payments",
    # transfers
    "balance_not_updated_after_bank_transfer": "transfers", "beneficiary_not_allowed": "transfers",
    "cancel_transfer": "transfers", "declined_transfer": "transfers", "failed_transfer": "transfers",
    "pending_transfer": "transfers", "receiving_money": "transfers", "transfer_into_account": "transfers",
    "transfer_not_received_by_recipient": "transfers", "transfer_timing": "transfers",
    # top up
    "automatic_top_up": "top_up", "balance_not_updated_after_cheque_or_cash_deposit": "top_up",
    "pending_top_up": "top_up", "top_up_by_cash_or_cheque": "top_up", "top_up_failed": "top_up",
    "top_up_limits": "top_up", "top_up_reverted": "top_up", "topping_up_by_card": "top_up",
    "verify_top_up": "top_up",
    # cash / ATM
    "atm_support": "cash_atm", "declined_cash_withdrawal": "cash_atm", "pending_cash_withdrawal": "cash_atm",
    "wrong_amount_of_cash_received": "cash_atm", "wrong_exchange_rate_for_cash_withdrawal": "cash_atm",
    # fx and fees
    "card_payment_fee_charged": "fx_fees", "cash_withdrawal_charge": "fx_fees", "exchange_charge": "fx_fees",
    "exchange_rate": "fx_fees", "exchange_via_app": "fx_fees", "extra_charge_on_statement": "fx_fees",
    "fiat_currency_support": "fx_fees", "supported_cards_and_currencies": "fx_fees",
    "top_up_by_bank_transfer_charge": "fx_fees", "top_up_by_card_charge": "fx_fees",
    "transfer_fee_charged": "fx_fees",
    # account / identity
    "age_limit": "account_identity", "country_support": "account_identity",
    "edit_personal_details": "account_identity", "passcode_forgotten": "account_identity",
    "terminate_account": "account_identity", "unable_to_verify_identity": "account_identity",
    "verify_my_identity": "account_identity", "verify_source_of_funds": "account_identity",
    "why_verify_identity": "account_identity",
    # fraud / security
    "compromised_card": "fraud_security", "lost_or_stolen_card": "fraud_security",
    "lost_or_stolen_phone": "fraud_security", "card_payment_not_recognised": "fraud_security",
    "cash_withdrawal_not_recognised": "fraud_security",
    "direct_debit_payment_not_recognised": "fraud_security",
}

# Urgent = the customer's money or account is at risk until someone acts.
URGENT_INTENTS: frozenset[str] = frozenset({
    "compromised_card", "lost_or_stolen_card", "lost_or_stolen_phone", "card_payment_not_recognised",
    "cash_withdrawal_not_recognised", "direct_debit_payment_not_recognised", "transaction_charged_twice",
    "card_swallowed", "wrong_amount_of_cash_received",
})

URGENCY_LEVELS = ("urgent", "normal")


def queue_for(intent: str) -> str:
    return INTENT_TO_QUEUE[intent]


def urgency_for(intent: str) -> str:
    return "urgent" if intent in URGENT_INTENTS else "normal"
