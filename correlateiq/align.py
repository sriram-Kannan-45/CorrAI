"""Step 3: Align Run 1 and Run 2 requests using method, normalized path, order, and fuzzy match."""

from __future__ import annotations

import re
from difflib import SequenceMatcher

from rapidfuzz import fuzz

from correlateiq.config import AlignmentConfig
from correlateiq.model import AlignmentPair, AlignmentResult, Request

_UUID_RE = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.IGNORECASE
)
_DIGITS_RE = re.compile(r"^\d+$")
_HEX_TOKEN_RE = re.compile(r"^[0-9a-f]{16,}$", re.IGNORECASE)
_ALNUM_TOKEN_RE = re.compile(r"^(?=.*[a-zA-Z])(?=.*\d)[A-Za-z0-9_-]{12,}$")


def normalize_path(path: str) -> str:
    """Normalize dynamic-looking path segments for structural alignment."""
    if not path or path == "/":
        return "/"
    parts = [p for p in path.split("/") if p]
    normalized: list[str] = []
    for seg in parts:
        if _DIGITS_RE.match(seg):
            normalized.append("{num}")
        elif _UUID_RE.match(seg):
            normalized.append("{uuid}")
        elif _HEX_TOKEN_RE.match(seg) or _ALNUM_TOKEN_RE.match(seg):
            normalized.append("{tok}")
        else:
            normalized.append(seg)
    return "/" + "/".join(normalized)


def _request_signature(req: Request) -> str:
    return f"{req.method.upper()}:{normalize_path(req.path)}"


def _pair_similarity(r1: Request, r2: Request) -> float:
    sig1 = _request_signature(r1)
    sig2 = _request_signature(r2)
    if sig1 == sig2:
        return 1.0
    if r1.method.upper() != r2.method.upper():
        path_sim = fuzz.ratio(normalize_path(r1.path), normalize_path(r2.path)) / 100.0
        return round(0.35 * path_sim, 4)

    path_sim = fuzz.ratio(normalize_path(r1.path), normalize_path(r2.path)) / 100.0
    keys1 = {k for k, _ in r1.query_params} | {k for k, _ in r1.form_params}
    keys2 = {k for k, _ in r2.query_params} | {k for k, _ in r2.form_params}
    if keys1 or keys2:
        key_sim = len(keys1 & keys2) / len(keys1 | keys2)
        score = 0.75 * path_sim + 0.25 * key_sim
    else:
        score = path_sim
    return round(score, 4)


def align_runs(
    run1: list[Request],
    run2: list[Request],
    config: AlignmentConfig | None = None,
) -> AlignmentResult:
    """Align Run 1 and Run 2 requests and evaluate overall alignment confidence.

    1. Matches exact `METHOD:normalized_path` in-order anchors via `SequenceMatcher`.
    2. Reconciles remaining exact `METHOD:normalized_path` requests that arrived out-of-order
       (e.g. concurrent SPA/AJAX API bursts firing in different completion order across runs).
    3. Falls back to same-method order/fuzzy matching above `config.fuzzy_threshold`.
    4. Emits unmatched entries and enforces `overall_confidence >= config.min_confidence`.
    """
    cfg = config or AlignmentConfig()
    if not run1 and not run2:
        return AlignmentResult(
            pairs=[],
            overall_confidence=0.0,
            passed=False,
            message="Both runs contain 0 kept requests after filtering.",
        )

    hosts1 = {r.host.lower() for r in run1 if r.host}
    hosts2 = {r.host.lower() for r in run2 if r.host}
    shared_hosts = hosts1 & hosts2
    if hosts1 and hosts2 and not shared_hosts:
        return AlignmentResult(
            pairs=[],
            overall_confidence=0.0,
            passed=False,
            unmatched_run1=[r.index for r in run1],
            unmatched_run2=[r.index for r in run2],
            message=(
                f"Target domain mismatch: Run 1 recorded {sorted(hosts1)} while "
                f"Run 2 recorded {sorted(hosts2)}. Please upload two recordings of the same domain."
            ),
        )

    sigs1 = [_request_signature(r) for r in run1]
    sigs2 = [_request_signature(r) for r in run2]
    matcher = SequenceMatcher(None, sigs1, sigs2, autojunk=False)

    matched_1_to_2: dict[int, tuple[int, str, float]] = {}
    used2: set[int] = set()

    # Pass 1: In-order exact SequenceMatcher anchors
    for tag, i1, i2, j1, _j2 in matcher.get_opcodes():
        if tag == "equal":
            for k in range(i2 - i1):
                idx1 = i1 + k
                idx2 = j1 + k
                matched_1_to_2[idx1] = (idx2, "exact", 1.0)
                used2.add(idx2)

    len1 = max(len(run1), 1)
    len2 = max(len(run2), 1)
    rem1 = [i for i in range(len(run1)) if i not in matched_1_to_2]
    rem2 = [j for j in range(len(run2)) if j not in used2]

    # Pass 2: Global exact METHOD:normalized_path match for concurrent/reordered requests
    still_rem1: list[int] = []
    for i1 in rem1:
        sig1 = sigs1[i1]
        norm_pos1 = i1 / len1
        exact_cands = [j2 for j2 in rem2 if j2 not in used2 and sigs2[j2] == sig1]
        if exact_cands:
            best_j = min(exact_cands, key=lambda j2: abs(norm_pos1 - (j2 / len2)))
            used2.add(best_j)
            matched_1_to_2[i1] = (best_j, "reordered", 0.95)
        else:
            still_rem1.append(i1)

    # Pass 3: Fuzzy / same-method fallback across remaining unmatched items
    rem2_fuzzy = [j for j in rem2 if j not in used2]
    for i1 in still_rem1:
        r1 = run1[i1]
        norm_pos1 = i1 / len1
        best_j = -1
        best_score = 0.0
        for j2 in rem2_fuzzy:
            if j2 in used2:
                continue
            r2 = run2[j2]
            if r1.method.upper() != r2.method.upper():
                continue
            sim = _pair_similarity(r1, r2)
            # Prefer higher similarity, tie-break by closer relative order
            if sim >= cfg.fuzzy_threshold and (
                sim > best_score
                or (
                    sim == best_score
                    and best_j >= 0
                    and abs(norm_pos1 - (j2 / len2)) < abs(norm_pos1 - (best_j / len2))
                )
            ):
                best_score = sim
                best_j = j2
        if best_j >= 0:
            used2.add(best_j)
            kind = "order" if abs(norm_pos1 - (best_j / len2)) < 0.1 else "fuzzy"
            matched_1_to_2[i1] = (best_j, kind, best_score)

    # Build ordered alignment list following Run 1 order, inserting unmatched Run 2 items
    pairs: list[AlignmentPair] = []
    unmatched_1: list[int] = []
    unmatched_2: list[int] = [j for j in range(len(run2)) if j not in used2]

    # Map unmatched Run 2 items to their closest preceding matched Run 1 index
    unmatched2_after: dict[int, list[int]] = {}
    last_r1_for_r2 = -1
    inv_2_to_1 = {j2: i1 for i1, (j2, _, _) in matched_1_to_2.items()}
    for j2 in range(len(run2)):
        if j2 in inv_2_to_1:
            last_r1_for_r2 = inv_2_to_1[j2]
        else:
            unmatched2_after.setdefault(last_r1_for_r2, []).append(j2)

    for j2 in unmatched2_after.get(-1, []):
        r2 = run2[j2]
        pairs.append(
            AlignmentPair(
                pair_index=len(pairs),
                run1_index=None,
                run2_index=r2.index,
                match_type="unmatched_run2",
                confidence=0.0,
                run1_request=None,
                run2_request=r2,
            )
        )

    for i1, r1 in enumerate(run1):
        if i1 in matched_1_to_2:
            j2, m_type, conf = matched_1_to_2[i1]
            r2 = run2[j2]
            pairs.append(
                AlignmentPair(
                    pair_index=len(pairs),
                    run1_index=r1.index,
                    run2_index=r2.index,
                    match_type=m_type,
                    confidence=conf,
                    run1_request=r1,
                    run2_request=r2,
                )
            )
        else:
            unmatched_1.append(r1.index)
            pairs.append(
                AlignmentPair(
                    pair_index=len(pairs),
                    run1_index=r1.index,
                    run2_index=None,
                    match_type="unmatched_run1",
                    confidence=0.0,
                    run1_request=r1,
                    run2_request=None,
                )
            )

        for j2 in unmatched2_after.get(i1, []):
            r2 = run2[j2]
            pairs.append(
                AlignmentPair(
                    pair_index=len(pairs),
                    run1_index=None,
                    run2_index=r2.index,
                    match_type="unmatched_run2",
                    confidence=0.0,
                    run1_request=None,
                    run2_request=r2,
                )
            )

    matched_pairs = [p for p in pairs if p.run1_index is not None and p.run2_index is not None]
    eff_len1 = sum(
        1 for r in run1 if not shared_hosts or not r.host or r.host.lower() in shared_hosts
    )
    eff_len2 = sum(
        1 for r in run2 if not shared_hosts or not r.host or r.host.lower() in shared_hosts
    )
    denom = max(min(eff_len1, eff_len2), len(matched_pairs), 1)
    overall = min(1.0, round(sum(p.confidence for p in matched_pairs) / denom, 4)) if pairs else 0.0
    passed = overall >= cfg.min_confidence
    if passed:
        msg = f"Aligned {len(matched_pairs)} pairs with confidence {overall:.2f}."
    else:
        msg = (
            f"Overall alignment confidence {overall:.2f} is below threshold "
            f"{cfg.min_confidence:.2f}. Please record a cleaner second run of the same "
            "business flow or review unmatched requests."
        )

    return AlignmentResult(
        pairs=pairs,
        overall_confidence=overall,
        passed=passed,
        unmatched_run1=unmatched_1,
        unmatched_run2=unmatched_2,
        message=msg,
    )
