"""Step 8: Deterministic transaction grouping rules and dependency validation."""

from __future__ import annotations

from correlateiq.config import GroupingConfig
from correlateiq.model import Correlation, CorrelationStatus, Request, Transaction
from correlateiq.naming import Namer, RuleBasedNamer, derive_action_from_path


def group_transactions(
    requests: list[Request],
    correlations: list[Correlation] | None = None,
    config: GroupingConfig | None = None,
    namer: Namer | None = None,
    tx_name_overrides: list[str] | None = None,
) -> list[Transaction]:
    """Group requests into Transaction Controllers using deterministic rules.

    Rules:
    - A new transaction starts at an HTML page navigation response (`text/html`).
    - A new transaction also starts when `think_time_ms > think_time_gap_ms`.
    - Redirect chains stay in the same transaction (already collapsed).
    - Execution order is preserved so extractors always precede first use.
    """
    if not requests:
        return []

    cfg = config or GroupingConfig()
    active_namer = namer or RuleBasedNamer()
    overrides = tx_name_overrides or []
    _ = correlations

    groups: list[list[Request]] = []
    current: list[Request] = []

    for idx, req in enumerate(requests):
        if idx == 0:
            current = [req]
            continue

        is_html_nav = cfg.new_tx_on_html and "text/html" in req.response_content_type.lower()
        is_think_gap = req.think_time_ms > cfg.think_time_gap_ms

        if is_html_nav or is_think_gap:
            groups.append(current)
            current = [req]
        else:
            current.append(req)

    if current:
        groups.append(current)

    transactions: list[Transaction] = []
    for tx_idx, reqs in enumerate(groups, start=1):
        override = overrides[tx_idx - 1] if tx_idx - 1 < len(overrides) else None
        tx_name = active_namer.name_transaction(tx_idx, reqs[0], override_name=override)
        sampler_names = {
            req.index: active_namer.name_sampler(tx_idx, seq, req)
            for seq, req in enumerate(reqs, start=1)
        }
        transactions.append(
            Transaction(
                id=f"tx_{tx_idx:02d}",
                name=tx_name,
                request_indices=[r.index for r in reqs],
                sampler_names=sampler_names,
            )
        )
    return transactions


def validate_transaction_move(
    transactions: list[Transaction],
    correlations: list[Correlation],
    request_index: int,
    target_tx_id: str,
) -> tuple[bool, str, list[Transaction]]:
    """Move a request between transactions and verify all extractor dependencies remain valid.

    Moving a request into a different transaction preserves or changes relative execution
    order depending on where it lands (appended to target transaction). This verifies that
    every approved correlation's source request still executes strictly BEFORE all usages.
    """
    target_exists = any(tx.id == target_tx_id for tx in transactions)
    if not target_exists:
        return False, f"Target transaction '{target_tx_id}' does not exist.", transactions

    updated: list[Transaction] = []
    found_req = False
    for tx in transactions:
        new_indices = [idx for idx in tx.request_indices if idx != request_index]
        if len(new_indices) != len(tx.request_indices):
            found_req = True
        if tx.id == target_tx_id:
            new_indices.append(request_index)
        updated.append(tx.model_copy(update={"request_indices": new_indices}))

    if not found_req:
        return False, f"Request index {request_index} not found in any transaction.", transactions

    # Remove empty transactions and check execution order
    non_empty = [tx for tx in updated if tx.request_indices]
    execution_order: list[int] = [idx for tx in non_empty for idx in tx.request_indices]
    pos_by_req = {req_idx: pos for pos, req_idx in enumerate(execution_order)}

    for corr in correlations:
        if corr.status != CorrelationStatus.APPROVED or corr.source_request_index is None:
            continue
        src_pos = pos_by_req.get(corr.source_request_index)
        if src_pos is None:
            continue
        for u_idx in corr.used_in_requests:
            use_pos = pos_by_req.get(u_idx)
            if use_pos is not None and src_pos >= use_pos:
                return (
                    False,
                    f"Invalid move: correlation '{corr.var_name}' extractor on request "
                    f"[{corr.source_request_index}] would execute after or at usage [{u_idx}].",
                    transactions,
                )

    return True, "Move valid; all extractor dependencies preserved.", non_empty


def action_from_tx_name(tx_name: str, fallback_path: str) -> str:
    """Extract clean action word from a transaction name like `TC01_Login`."""
    if "_" in tx_name:
        return tx_name.split("_", 1)[1]
    return derive_action_from_path(fallback_path)
