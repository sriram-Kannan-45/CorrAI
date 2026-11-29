"""Step 8: Deterministic transaction grouping rules and dependency validation."""

from __future__ import annotations

from difflib import SequenceMatcher

from correlateiq.config import GroupingConfig
from correlateiq.jmx_reader import RecordedSampler, generalize_url_path, normalize_jmx_path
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


def group_transactions_from_jmx(
    requests: list[Request],
    recorded_samplers: list[RecordedSampler],
    *,
    config: GroupingConfig | None = None,
    namer: Namer | None = None,
) -> tuple[list[Transaction], int]:
    """Group kept requests into Transaction Controllers using a recorded non-correlated JMX.

    Uses ordered multi-pass sequence alignment (exact path, generalized dynamic path, and
    within-gap reordered fallback) so requests under each `<TransactionController>` land
    under the corresponding controller while preserving sequential request order.

    Returns `(transactions, matched_count)`. When `matched_count == 0` or no Transaction
    Controllers were matched, returns `([], 0)` so callers can fall back to heuristics.
    """
    _ = config
    if not requests or not recorded_samplers:
        return [], 0
    if not any(s.tx_name for s in recorded_samplers):
        return [], 0

    active_namer = namer or RuleBasedNamer()

    req_norm_paths = [normalize_jmx_path(r.path)[1] for r in requests]
    req_gen_paths = [generalize_url_path(p) for p in req_norm_paths]

    mapped: list[RecordedSampler | None] = [None] * len(requests)
    used_rec: set[int] = set()

    # Pass 1: exact ordered (method, normalized path) matching
    req_exact = [(r.method.upper(), p) for r, p in zip(requests, req_norm_paths, strict=True)]
    rec_exact = [(s.method.upper(), s.norm_path) for s in recorded_samplers]
    sm_exact = SequenceMatcher(None, req_exact, rec_exact, autojunk=False)
    for block in sm_exact.get_matching_blocks():
        for offset in range(block.size):
            r_i = block.a + offset
            c_j = block.b + offset
            mapped[r_i] = recorded_samplers[c_j]
            used_rec.add(c_j)

    # Pass 2 & 3: fill remaining gaps via generalized path sequence alignment + local bag match
    anchors: list[tuple[int, int]] = [(-1, -1)]
    for r_i, samp in enumerate(mapped):
        if samp is not None:
            anchors.append((r_i, samp.index))
    anchors.append((len(requests), len(recorded_samplers)))

    for idx in range(len(anchors) - 1):
        r_start, c_start = anchors[idx][0] + 1, anchors[idx][1] + 1
        r_end, c_end = anchors[idx + 1]
        if r_start >= r_end or c_start >= c_end:
            continue

        gap_reqs = list(range(r_start, r_end))
        gap_recs = [j for j in range(c_start, c_end) if j not in used_rec]
        if not gap_recs:
            continue

        req_gen_sigs = [(requests[r_i].method.upper(), req_gen_paths[r_i]) for r_i in gap_reqs]
        rec_gen_sigs = [
            (recorded_samplers[c_j].method.upper(), recorded_samplers[c_j].gen_path)
            for c_j in gap_recs
        ]
        sm_gen = SequenceMatcher(None, req_gen_sigs, rec_gen_sigs, autojunk=False)
        for block in sm_gen.get_matching_blocks():
            for offset in range(block.size):
                r_i = gap_reqs[block.a + offset]
                c_j = gap_recs[block.b + offset]
                if mapped[r_i] is None and c_j not in used_rec:
                    mapped[r_i] = recorded_samplers[c_j]
                    used_rec.add(c_j)

        # Within-gap concurrent/reordered fallback for exact or generalized signatures
        remaining_recs = [j for j in gap_recs if j not in used_rec]
        for r_i in gap_reqs:
            if mapped[r_i] is not None:
                continue
            r_sig_exact = req_exact[r_i]
            r_sig_gen = (requests[r_i].method.upper(), req_gen_paths[r_i])
            hit = next(
                (j for j in remaining_recs if rec_exact[j] == r_sig_exact),
                None,
            )
            if hit is None:
                hit = next(
                    (
                        j
                        for j in remaining_recs
                        if (recorded_samplers[j].method.upper(), recorded_samplers[j].gen_path)
                        == r_sig_gen
                    ),
                    None,
                )
            if hit is not None:
                mapped[r_i] = recorded_samplers[hit]
                used_rec.add(hit)
                remaining_recs.remove(hit)

    matched_count = sum(1 for m in mapped if m is not None and m.tx_name is not None)
    if matched_count == 0:
        return [], 0

    # Resolve tx_key per request, propagating neighboring transactions for unmatched requests
    raw_keys: list[tuple[str | None, str | None] | None] = [
        (m.tx_id, m.tx_name) if (m is not None and m.tx_name is not None) else None
        for m in mapped
    ]
    resolved_keys: list[tuple[str | None, str | None]] = []
    for i, key in enumerate(raw_keys):
        if key is not None:
            resolved_keys.append(key)
            continue
        prev_key = next(
            (raw_keys[k] for k in range(i - 1, -1, -1) if raw_keys[k] is not None),
            None,
        )
        next_key = next(
            (raw_keys[k] for k in range(i + 1, len(raw_keys)) if raw_keys[k] is not None),
            None,
        )
        if prev_key is not None:
            resolved_keys.append(prev_key)
        elif next_key is not None:
            resolved_keys.append(next_key)
        else:
            resolved_keys.append((None, None))

    # Group contiguous runs of identical tx_key while preserving request execution order
    tx_groups: list[tuple[tuple[str | None, str | None], list[Request]]] = []
    for req, key in zip(requests, resolved_keys, strict=True):
        if not tx_groups or tx_groups[-1][0] != key:
            tx_groups.append((key, [req]))
        else:
            tx_groups[-1][1].append(req)

    transactions: list[Transaction] = []
    for tx_idx, ((_tx_id, tx_name), reqs) in enumerate(tx_groups, start=1):
        final_name = tx_name or active_namer.name_transaction(tx_idx, reqs[0])
        sampler_names = {
            req.index: active_namer.name_sampler(tx_idx, seq, req)
            for seq, req in enumerate(reqs, start=1)
        }
        transactions.append(
            Transaction(
                id=f"tx_{tx_idx:02d}",
                name=final_name,
                request_indices=[r.index for r in reqs],
                sampler_names=sampler_names,
            )
        )
    return transactions, matched_count


def action_from_tx_name(tx_name: str, fallback_path: str) -> str:
    """Extract clean action word from a transaction name like `TC01_Login`."""
    if "_" in tx_name:
        return tx_name.split("_", 1)[1]
    return derive_action_from_path(fallback_path)
